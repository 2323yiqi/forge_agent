import asyncio
from contextlib import AsyncExitStack
from pathlib import Path

import httpx
import pytest

from qtrade_agent import Decision, ModelResponse, ModelSpec, SkillRegistry
from qtrade_agent.service import create_app
from qtrade_app import build_tool_pool, discover_agents
from qtrade_app.tools.ashare import _parse_quote_line, normalize_symbol


def test_normalize_symbol():
    assert normalize_symbol("600519") == "sh600519"
    assert normalize_symbol("000001") == "sz000001"
    assert normalize_symbol("300750") == "sz300750"
    assert normalize_symbol("830799") == "bj830799"
    assert normalize_symbol("SH000001") == "sh000001"
    with pytest.raises(ValueError):
        normalize_symbol("AAPL")


def test_parse_quote_line():
    raw = (
        'v_sh600519="1~贵州茅台~600519~1531.49~1526.75~1518.75~20681~0~0~0~0~0~0~0~0~0~0~0~0~0~'
        '0~0~0~0~0~0~0~0~0~0~20261225161444~4.74~0.31~1537.70~1518.00~0~0~316658~0.17~23.30~'
        '0~0~0~0~19144.87~19144.87~8.00";'
    )
    quote = _parse_quote_line(raw)
    assert quote is not None
    assert quote["symbol"] == "sh600519"
    assert quote["name"] == "贵州茅台"
    assert quote["price"] == 1531.49
    assert quote["change_pct"] == 0.31
    assert quote["pe"] == 23.30
    assert quote["pb"] == 8.00


def test_discover_agents_skips_unconfigured_and_loads_ready(tmp_path, monkeypatch):
    ready = tmp_path / "alpha"
    ready.mkdir()
    (ready / "instructions.md").write_text("测试角色", encoding="utf-8")
    (ready / "agent.yaml").write_text(
        "name: alpha\n"
        'version: "1.0"\n'
        "instructions: instructions.md\n"
        "model:\n"
        "  provider: openai\n"
        "  name: deepseek-chat\n"
        "  base_url: https://api.deepseek.com/v1\n"
        "  api_key_env: ALPHA_TEST_KEY\n"
        "tools:\n"
        "  - get_market_overview\n",
        encoding="utf-8",
    )

    missing_key = tmp_path / "beta"
    missing_key.mkdir()
    (missing_key / "instructions.md").write_text("缺少密钥", encoding="utf-8")
    (missing_key / "agent.yaml").write_text(
        "name: beta\n"
        'version: "1.0"\n'
        "instructions: instructions.md\n"
        "model:\n"
        "  provider: openai\n"
        "  name: qwen-plus\n"
        "  base_url: https://dashscope.aliyuncs.com/compatible-mode/v1\n"
        "  api_key_env: MISSING_BETA_KEY\n",
        encoding="utf-8",
    )

    monkeypatch.setenv("ALPHA_TEST_KEY", "sk-test-alpha")
    monkeypatch.delenv("MISSING_BETA_KEY", raising=False)
    loaded = discover_agents(tmp_path, tools=build_tool_pool())
    assert list(loaded) == ["alpha"]
    assert "get_market_overview" in loaded["alpha"].tools


async def test_dynamic_agent_creation_api(tmp_path):
    class StubProvider:
        async def generate(self, request):
            return ModelResponse(decision=Decision(answer="已收到报销单并完成初审"))

    agents_dir = tmp_path / "agents"
    agents_dir.mkdir()
    app = create_app(
        tmp_path / "data",
        {},
        api_key="test-token",
        agents_dir=agents_dir,
        tool_pool=build_tool_pool(),
        skill_registry=SkillRegistry.discover(Path(__file__).parents[1] / "skills"),
        default_model=ModelSpec(provider="stub", name="deepseek-chat"),
        providers={"stub": StubProvider()},
        suggested_models=("deepseek-chat", "deepseek-reasoner"),
    )
    headers = {"Authorization": "Bearer test-token"}
    async with AsyncExitStack() as stack:
        await stack.enter_async_context(app.router.lifespan_context(app))
        client = await stack.enter_async_context(
            httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
        )
        opts = (await client.get("/v1/agent-options", headers=headers)).json()
        assert opts["enabled"] is True
        assert opts["default_model"] == "deepseek-chat"
        assert any(t["name"] == "get_market_overview" for t in opts["tools"])

        created = await client.post(
            "/v1/agents",
            headers=headers,
            json={
                "name": "finance_reviewer",
                "description": "财务报销初审数字员工",
                "instructions": "负责核查报销单据合规性。",
                "model_name": "deepseek-reasoner",
                "temperature": 0.2,
                "tools": ["get_market_overview"],
            },
        )
        assert created.status_code == 201, created.text
        info = created.json()
        assert info["name"] == "finance_reviewer"
        assert info["model"] == "deepseek-reasoner"
        assert info["can_start"] is True
        assert (agents_dir / "finance_reviewer" / "agent.yaml").is_file()
        assert (agents_dir / "finance_reviewer" / "instructions.md").is_file()

        dup = await client.post(
            "/v1/agents",
            headers=headers,
            json={"name": "finance_reviewer", "instructions": "dup"},
        )
        assert dup.status_code == 409

        task = (
            await client.post(
                "/v1/tasks",
                headers=headers,
                json={"agent": "finance_reviewer", "input": "审核报销单 EXP-1"},
            )
        ).json()
        run = (
            await client.post(f"/v1/tasks/{task['id']}/runs", headers=headers)
        ).json()
        for _ in range(100):
            state = (await client.get(f"/v1/runs/{run['id']}", headers=headers)).json()
            if state["status"] == "succeeded":
                break
            await asyncio.sleep(0.02)
        assert state["status"] == "succeeded"
        assert "初审" in state["output"]

        cfg = (await client.get("/v1/agents/finance_reviewer/config", headers=headers)).json()
        assert cfg["name"] == "finance_reviewer"
        assert cfg["tools"] == ["get_market_overview"]
        assert "报销单据" in cfg["instructions"]

        updated = await client.put(
            "/v1/agents/finance_reviewer",
            headers=headers,
            json={
                "description": "财务报销初审数字员工（已更新）",
                "instructions": "严格核查发票真伪与预算。",
                "model_name": "deepseek-chat",
                "temperature": 0.1,
                "tools": ["finance__get_claim"],
            },
        )
        assert updated.status_code == 200, updated.text
        uinfo = updated.json()
        assert uinfo["version"] == "1.1"
        assert uinfo["description"] == "财务报销初审数字员工（已更新）"
        assert uinfo["tools"] == ["finance__get_claim"]
        assert "严格核查发票真伪" in (agents_dir / "finance_reviewer" / "instructions.md").read_text(
            encoding="utf-8"
        )

        deleted = await client.delete("/v1/agents/finance_reviewer", headers=headers)
        assert deleted.status_code == 204
        assert not (agents_dir / "finance_reviewer").exists()
        assert (await client.get("/v1/agents/finance_reviewer", headers=headers)).status_code == 404


def test_builtin_finance_and_hr_digital_employees(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test-key")
    root = Path(__file__).parents[1]
    skills = SkillRegistry.discover(root / "skills")
    loaded = discover_agents(root / "agents", tools=build_tool_pool(), skills=skills)
    assert "finance_reviewer" in loaded
    assert "hr_recruiter" in loaded
    assert loaded["finance_reviewer"].tools["finance__approve_and_pay"].write is True
    assert loaded["hr_recruiter"].tools["hr__send_interview_invite"].write is True
    assert loaded["hr_recruiter"].tools["hr__tag_candidate"].write is False
    assert "reimbursement-policy" in loaded["finance_reviewer"].skills
    assert "jd-screening-rubric" in loaded["hr_recruiter"].skills
