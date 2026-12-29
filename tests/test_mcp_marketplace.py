"""End-to-end tests for mcp.yaml, pluggable finance/HR MCP servers, and Marketplace API."""

from __future__ import annotations

import shutil
import sys
from contextlib import AsyncExitStack
from pathlib import Path

import httpx
import pytest
import yaml

from forge_agent import (
    Action,
    AgentRuntime,
    AgentSpec,
    Decision,
    MCPClientManager,
    MCPConfigFile,
    MCPServerConfig,
    MCPToolError,
    ModelResponse,
    ModelSpec,
    RunStatus,
    SkillRegistry,
    ToolRegistry,
    build_agent,
)
from forge_agent.mcp.config import expand_template
from forge_agent.service import create_app
from forge_app.tools import build_builtin_tools

ROOT = Path(__file__).resolve().parents[1]


def test_mcp_config_load_expand_and_save(tmp_path, monkeypatch):
    monkeypatch.setenv("ERP_TEST_TOKEN", "secret-123")
    monkeypatch.delenv("UNSET_MCP_VAR", raising=False)
    assert expand_template("${PYTHON}") == sys.executable
    assert expand_template("${ROOT}/a", root=tmp_path) == f"{tmp_path}/a"
    assert expand_template("Bearer ${ERP_TEST_TOKEN}") == "Bearer secret-123"
    assert expand_template("${UNSET_MCP_VAR:-fallback}") == "fallback"
    with pytest.raises(ValueError, match="UNSET_MCP_VAR"):
        expand_template("${UNSET_MCP_VAR}")

    root_cfg = MCPConfigFile.load(ROOT / "mcp.yaml")
    assert {"finance", "hr", "samples"} <= set(root_cfg.servers)
    assert root_cfg.servers["finance"].enabled is True
    assert root_cfg.servers["hr"].internal_writes == ("tag_candidate",)
    assert root_cfg.servers["samples"].enabled is False

    out = tmp_path / "mcp.yaml"
    root_cfg.save(out)
    reloaded = MCPConfigFile.load(out)
    assert reloaded == root_cfg

    bad = tmp_path / "bad.yaml"
    bad.write_text("servers:\n  a:\n    transport: http\n", encoding="utf-8")
    with pytest.raises(ValueError, match="url"):
        MCPConfigFile.load(bad)


async def test_finance_and_hr_mcp_servers_end_to_end(tmp_path):
    cfg = MCPConfigFile.load(ROOT / "mcp.yaml")
    registry = ToolRegistry()
    async with MCPClientManager(registry) as manager:
        fin_tools = await cfg.servers["finance"].connect(manager, root=ROOT)
        hr_tools = await cfg.servers["hr"].connect(manager, root=ROOT)

        assert set(fin_tools) == {
            "finance__get_claim",
            "finance__verify_invoice",
            "finance__get_dept_budget",
            "finance__approve_and_pay",
        }
        assert set(hr_tools) == {
            "hr__get_resume",
            "hr__check_talent_pool",
            "hr__find_free_slots",
            "hr__tag_candidate",
            "hr__send_interview_invite",
        }
        assert registry["finance__get_claim"].write is False
        assert registry["finance__approve_and_pay"].write is True
        assert registry["finance__approve_and_pay"].source.startswith("mcp:finance:")
        assert registry["hr__tag_candidate"].write is False
        assert registry["hr__send_interview_invite"].write is True
        assert registry["hr__send_interview_invite"].source.startswith("mcp:hr:")

        # Deterministic guardrails executed inside the MCP server subprocesses
        bad_slot = await registry["hr__find_free_slots"].handler({"role": "产品经理"}, None)
        assert bad_slot["found"] is False and bad_slot["slots"] == []

        with pytest.raises(MCPToolError):
            await registry["hr__send_interview_invite"].handler(
                {
                    "candidate_id": "CAND-2026-3043",
                    "slot": "2026-12-29 14:00-15:00",
                    "message": "hi",
                },
                "op-cooldown-1",
            )

        with pytest.raises(MCPToolError):
            await registry["finance__approve_and_pay"].handler(
                {
                    "claim_id": "EXP-2026-0893",
                    "decision": "approve",
                    "approved_amount": 2160.0,
                    "comment": "should fail on duplicate/invalid invoice",
                },
                "op-invalid-1",
            )

        # Full runtime run with approval gate for finance__approve_and_pay over MCP
        class FinanceStubProvider:
            async def generate(self, request):
                tool_msgs = [m for m in request.messages if m["role"] == "tool"]
                if not tool_msgs:
                    return ModelResponse(
                        decision=Decision(
                            actions=[
                                Action(
                                    tool="finance__get_claim",
                                    arguments={"claim_id": "EXP-2026-0892"},
                                )
                            ]
                        )
                    )
                if len(tool_msgs) == 1:
                    return ModelResponse(
                        decision=Decision(
                            actions=[
                                Action(
                                    tool="finance__approve_and_pay",
                                    arguments={
                                        "claim_id": "EXP-2026-0892",
                                        "decision": "approve",
                                        "approved_amount": 1120.0,
                                        "comment": "发票合规且预算充足",
                                    },
                                )
                            ]
                        )
                    )
                return ModelResponse(decision=Decision(answer="报销单 EXP-2026-0892 已审批打款。"))

        skills = SkillRegistry.discover(ROOT / "skills")
        spec = AgentSpec.load(ROOT / "agents/finance_reviewer/agent.yaml").model_copy(
            update={"model": ModelSpec(provider="stub", name="test-model")}
        )
        agent = build_agent(
            spec,
            providers={"stub": FinanceStubProvider()},
            tools=registry,
            skills=skills,
        )
        async with AgentRuntime.open(tmp_path / "rt", {"finance_reviewer": agent}) as rt:
            task = await rt.tasks.create("finance_reviewer", "审核 EXP-2026-0892")
            run = await rt.runs.start(task.id)
            waiting = await rt.runs.wait(run.id)
            assert waiting.status == RunStatus.WAITING
            assert waiting.waiting_payload["actions"][0]["tool"] == "finance__approve_and_pay"

            await rt.runs.resume(
                waiting.id,
                interrupt_id=waiting.waiting_payload["interrupt_id"],
                approved=True,
            )
            done = await rt.runs.wait(waiting.id)
            assert done.status == RunStatus.SUCCEEDED
            assert "EXP-2026-0892" in (done.output or "")
            steps = await rt.steps.list(done.id)
            pay_step = next(s for s in steps if s.name == "finance__approve_and_pay")
            assert pay_step.output["voucher_no"].startswith("VCH-")
            assert pay_step.output["operation_id"] == pay_step.operation_id

        # Disconnecting one MCP server leaves sibling MCP server connected and functional
        await manager.disconnect("finance")
        assert not manager.is_connected("finance")
        assert "finance__get_claim" not in registry
        assert manager.is_connected("hr")
        resume = await registry["hr__get_resume"].handler({"candidate_id": "CAND-2026-3041"}, None)
        assert resume["found"] is True


async def test_marketplace_api_mcp_and_skill_lifecycle(tmp_path):
    class StubProvider:
        async def generate(self, request):
            return ModelResponse(decision=Decision(answer="ok"))

    agents_dir = tmp_path / "agents"
    skills_dir = tmp_path / "skills"
    shutil.copytree(ROOT / "skills/reimbursement-policy", skills_dir / "reimbursement-policy")

    fin_dir = agents_dir / "finance_reviewer"
    fin_dir.mkdir(parents=True)
    (fin_dir / "instructions.md").write_text("财务数字员工测试指令", encoding="utf-8")
    (fin_dir / "agent.yaml").write_text(
        yaml.safe_dump(
            {
                "name": "finance_reviewer",
                "version": "1.0",
                "description": "财务初审",
                "instructions": "instructions.md",
                "model": {"provider": "stub", "name": "test-model"},
                "skills": ["reimbursement-policy"],
                "tools": [
                    "finance__get_claim",
                    "finance__verify_invoice",
                    "finance__get_dept_budget",
                    "finance__approve_and_pay",
                ],
                "context": {
                    "max_tokens": 16384,
                    "memory_items": 5,
                    "history_turns": 4,
                    "tool_rounds": 6,
                },
            },
            allow_unicode=True,
            sort_keys=False,
        ),
        encoding="utf-8",
    )

    mcp_path = tmp_path / "mcp.yaml"
    MCPConfigFile(
        servers={
            "finance": MCPServerConfig(
                name="finance",
                display_name="财务 MCP",
                description="财务演示服务",
                category="财务",
                transport="stdio",
                enabled=True,
                builtin=True,
                command="${PYTHON}",
                args=("-m", "forge_app.mcp_servers.finance"),
                read_only=("get_claim", "verify_invoice", "get_dept_budget"),
            ),
            "samples": MCPServerConfig(
                name="samples",
                display_name="示例 MCP",
                description="示例演示服务",
                category="演示",
                transport="stdio",
                enabled=False,
                builtin=True,
                command="${PYTHON}",
                args=(str(ROOT / "examples/sample_mcp.py"),),
                read_only=("sample.lookup",),
            ),
        }
    ).save(mcp_path)

    app = create_app(
        tmp_path / "data",
        {},
        api_key="market-token",
        agents_dir=agents_dir,
        tool_pool=build_builtin_tools(),
        skill_registry=SkillRegistry.discover(skills_dir),
        default_model=ModelSpec(provider="stub", name="test-model"),
        providers={"stub": StubProvider()},
        mcp_config_path=mcp_path,
        skills_dir=skills_dir,
        discover_agents_on_startup=True,
    )
    headers = {"Authorization": "Bearer market-token"}

    async with AsyncExitStack() as stack:
        await stack.enter_async_context(app.router.lifespan_context(app))
        client = await stack.enter_async_context(
            httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
        )

        # Startup auto-connected finance MCP and auto-discovered finance_reviewer
        agents = (await client.get("/v1/agents", headers=headers)).json()
        assert [a["name"] for a in agents] == ["finance_reviewer"]

        market = (await client.get("/v1/marketplace", headers=headers)).json()
        assert market["enabled"] is True
        assert market["mcp_enabled"] is True
        assert market["skills_enabled"] is True
        by_name = {s["name"]: s for s in market["mcp_servers"]}
        assert by_name["finance"]["status"] == "connected"
        assert by_name["finance"]["used_by_agents"] == ["finance_reviewer"]
        assert len(by_name["finance"]["tools"]) == 4
        assert by_name["samples"]["status"] == "disabled"
        assert market["skills"][0]["name"] == "reimbursement-policy"
        assert market["skills"][0]["ready"] is True
        assert any(t["name"] == "get_market_overview" for t in market["builtin_tools"])

        # Enable samples MCP dynamically at runtime
        enabled_samples = (
            await client.post(
                "/v1/marketplace/mcp/samples/toggle",
                headers=headers,
                json={"enabled": True},
            )
        ).json()
        assert enabled_samples["status"] == "connected"
        tool_names = {t["name"] for t in enabled_samples["tools"]}
        assert {"samples__sample_lookup", "samples__save"} <= tool_names

        opts = (await client.get("/v1/agent-options", headers=headers)).json()
        assert any(t["name"] == "samples__sample_lookup" for t in opts["tools"])
        assert opts["skill_details"][0]["requires_tools"]

        # Disable finance MCP -> unloads idle finance_reviewer and marks skill unready
        disabled_fin = (
            await client.post(
                "/v1/marketplace/mcp/finance/toggle",
                headers=headers,
                json={"enabled": False},
            )
        ).json()
        assert disabled_fin["status"] == "disabled"
        agents_after_disable = (await client.get("/v1/agents", headers=headers)).json()
        assert agents_after_disable == []
        market_after_disable = (await client.get("/v1/marketplace", headers=headers)).json()
        assert market_after_disable["skills"][0]["ready"] is False
        assert market_after_disable["skills"][0]["missing_tools"]

        # Re-enable finance MCP -> auto-recovers finance_reviewer
        reenabled_fin = (
            await client.post(
                "/v1/marketplace/mcp/finance/toggle",
                headers=headers,
                json={"enabled": True},
            )
        ).json()
        assert reenabled_fin["status"] == "connected"
        agents_after_enable = (await client.get("/v1/agents", headers=headers)).json()
        assert [a["name"] for a in agents_after_enable] == ["finance_reviewer"]

        # Editing finance_reviewer preserves context.memory_items on disk
        upd = await client.put(
            "/v1/agents/finance_reviewer",
            headers=headers,
            json={
                "description": "财务初审（已更新）",
                "instructions": "新版财务数字员工指令",
                "model_name": "test-model",
                "temperature": 0.2,
                "tools": [
                    "finance__get_claim",
                    "finance__verify_invoice",
                    "finance__get_dept_budget",
                    "finance__approve_and_pay",
                ],
                "skills": ["reimbursement-policy"],
            },
        )
        assert upd.status_code == 200, upd.text
        saved_spec = AgentSpec.load(fin_dir / "agent.yaml")
        assert saved_spec.context.memory_items == 5

        # Custom MCP server CRUD + secret masking + persistence
        created_mcp = await client.post(
            "/v1/marketplace/mcp",
            headers=headers,
            json={
                "name": "custom_demo",
                "display_name": "自定义示例服务",
                "description": "动态新增的 MCP",
                "category": "研发",
                "transport": "stdio",
                "enabled": True,
                "command": "${PYTHON}",
                "args": [str(ROOT / "examples/sample_mcp.py")],
                "env": {"API_SECRET_KEY": "raw-secret-val", "PUBLIC_TAG": "v1"},
                "read_only": ["sample.lookup"],
            },
        )
        assert created_mcp.status_code == 201, created_mcp.text
        cm = created_mcp.json()
        assert cm["status"] == "connected"
        assert cm["env"]["API_SECRET_KEY"] == "******"
        assert cm["env"]["PUBLIC_TAG"] == "v1"

        # Update preserving masked secret
        updated_mcp = await client.put(
            "/v1/marketplace/mcp/custom_demo",
            headers=headers,
            json={
                "display_name": "自定义示例服务 v2",
                "description": "更新描述",
                "category": "研发",
                "transport": "stdio",
                "enabled": True,
                "command": "${PYTHON}",
                "args": [str(ROOT / "examples/sample_mcp.py")],
                "env": {"API_SECRET_KEY": "******", "PUBLIC_TAG": "v2"},
                "read_only": ["sample.lookup"],
            },
        )
        assert updated_mcp.status_code == 200
        persisted = MCPConfigFile.load(mcp_path)
        assert persisted.servers["custom_demo"].env["API_SECRET_KEY"] == "raw-secret-val"
        assert persisted.servers["custom_demo"].env["PUBLIC_TAG"] == "v2"

        reconnected = await client.post(
            "/v1/marketplace/mcp/custom_demo/reconnect", headers=headers
        )
        assert reconnected.status_code == 200
        assert reconnected.json()["status"] == "connected"

        del_mcp = await client.delete("/v1/marketplace/mcp/custom_demo", headers=headers)
        assert del_mcp.status_code == 204
        assert "custom_demo" not in MCPConfigFile.load(mcp_path).servers

        # Skill Marketplace CRUD + agent binding protection
        created_skill = await client.post(
            "/v1/marketplace/skills",
            headers=headers,
            json={
                "name": "sample-sop",
                "description": "自定义示例 SOP",
                "version": "1.0",
                "requires_tools": ["samples__sample_lookup"],
                "instructions": "# SOP\n1. 先调用 samples__sample_lookup。",
            },
        )
        assert created_skill.status_code == 201, created_skill.text
        assert created_skill.json()["ready"] is True

        # Create agent bound to this skill
        new_agent = await client.post(
            "/v1/agents",
            headers=headers,
            json={
                "name": "sample_worker",
                "description": "示例数字员工",
                "instructions": "先 load_skill('sample-sop')",
                "tools": ["samples__sample_lookup"],
                "skills": ["sample-sop"],
            },
        )
        assert new_agent.status_code == 201, new_agent.text

        # Cannot delete skill while bound to sample_worker
        blocked_del = await client.delete("/v1/marketplace/skills/sample-sop", headers=headers)
        assert blocked_del.status_code == 409

        # Updating skill refreshes disk SKILL.md and rebinds idle agent without tamper error
        upd_skill = await client.put(
            "/v1/marketplace/skills/sample-sop",
            headers=headers,
            json={
                "description": "自定义示例 SOP v2",
                "version": "1.1",
                "requires_tools": ["samples__sample_lookup"],
                "instructions": "# SOP v2\n1. 严格调用 samples__sample_lookup。",
            },
        )
        assert upd_skill.status_code == 200
        assert "SOP v2" in (skills_dir / "sample-sop" / "SKILL.md").read_text(encoding="utf-8")

        # Delete agent then uninstall skill cleanly
        assert (await client.delete("/v1/agents/sample_worker", headers=headers)).status_code == 204
        assert (
            await client.delete("/v1/marketplace/skills/sample-sop", headers=headers)
        ).status_code == 204
        assert not (skills_dir / "sample-sop").exists()
