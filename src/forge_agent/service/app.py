"""Single-owner FastAPI adapter for trusted operators."""

import asyncio
import logging
import shutil
from collections.abc import Mapping
from contextlib import asynccontextmanager
from importlib.metadata import version
from pathlib import Path
from secrets import compare_digest
from typing import Annotated

import yaml
from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, PlainTextResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles
from sse_starlette import EventSourceResponse

from forge_agent.agents.factory import ModelAgent, build_agent
from forge_agent.agents.spec import AgentSpec, ContextSpec
from forge_agent.domain.models import AgentEvent, Run, RunStatus, Task
from forge_agent.engine.contracts import Agent, Settings, Tool
from forge_agent.governance.policy import Governance, Permissions
from forge_agent.kernel.lifecycle.transitions import LifecycleError
from forge_agent.kernel.runtime import AgentRuntime
from forge_agent.models.base import ModelProvider, ModelSpec
from forge_agent.observability.models import Metrics, ModelPrice, Trace, UsageReport
from forge_agent.observability.prometheus import render
from forge_agent.orchestration.contracts import AgentMessage
from forge_agent.service.contracts import (
    AgentConfigView,
    AgentInfo,
    AgentOptions,
    Approval,
    Availability,
    CreateAgent,
    CreateTask,
    Limit,
    Offset,
    Receipt,
    RunView,
    SkillOption,
    ToolOption,
    UpdateAgent,
)
from forge_agent.service.evaluations import evaluation_router
from forge_agent.service.marketplace import MarketplaceController, marketplace_router
from forge_agent.service.resources import Runtime, router
from forge_agent.skills.registry import SkillRegistry
from forge_agent.tools.registry import ToolRegistry

logger = logging.getLogger(__name__)


def create_app(
    directory: str | Path,
    agents: dict[str, Agent | ModelAgent],
    *,
    api_key: str,
    console_dir: str | Path | None = None,
    entrypoints: set[str] | None = None,
    settings: Settings | None = None,
    governance: Governance | None = None,
    prices: dict[tuple[str, str], ModelPrice] | None = None,
    agents_dir: str | Path | None = None,
    tool_pool: Mapping[str, Tool] | None = None,
    skill_registry: SkillRegistry | None = None,
    default_model: ModelSpec | None = None,
    providers: Mapping[str, ModelProvider] | None = None,
    suggested_models: tuple[str, ...] = (),
    mcp_config_path: str | Path | None = None,
    skills_dir: str | Path | None = None,
    discover_agents_on_startup: bool = False,
    only_agents: set[str] | None = None,
) -> FastAPI:
    """Mount pre-bound roles. By default only roles without parents are public entry points."""
    if not api_key or not api_key.isascii() or not api_key.isprintable() or " " in api_key:
        raise ValueError("Provide a non-empty ASCII bearer token without whitespace")
    agents = dict(agents)
    if entrypoints is None:
        entrypoints = set(agents) - {name for agent in agents.values() for name in agent.subagents}
    if not entrypoints <= agents.keys():
        raise ValueError("Unknown entry point")
    policy = governance or Governance()
    allowed = entrypoints.difference(policy.deny_agents)
    live_tools = ToolRegistry(tool_pool or {})
    live_skills = skill_registry if skill_registry is not None else SkillRegistry()

    def _has_active_runs(rt: Runtime, name: str) -> bool:
        row = rt.repo.db.execute(
            """
            SELECT 1 FROM runs r JOIN tasks t ON t.id = r.parent
            WHERE json_extract(r.body, '$.status') IN ('queued', 'running', 'waiting', 'cancelling')
              AND json_extract(t.body, '$.agent') = ?
            LIMIT 1
            """,
            (name,),
        ).fetchone()
        return row is not None

    marketplace = MarketplaceController(
        tool_registry=live_tools,
        skill_registry=live_skills,
        agents=agents,
        allowed=allowed,
        policy=policy,
        has_active_runs=_has_active_runs,
        mcp_config_path=mcp_config_path,
        skills_dir=skills_dir,
        agents_dir=agents_dir,
        providers=providers,
        discover_agents_on_startup=discover_agents_on_startup,
        only_agents=only_agents,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        async with marketplace.mcp_manager:
            await marketplace.startup()
            async with AgentRuntime.open(
                directory, agents, settings=settings, governance=policy, prices=prices
            ) as rt:
                app.state.runtime = rt
                app.state.marketplace = marketplace
                async with asyncio.TaskGroup() as watchers:
                    app.state.watchers = watchers
                    yield

    app = FastAPI(title="Forge Agent", version=version("forge-agent"), lifespan=lifespan)
    auth = HTTPBearer(auto_error=False)

    async def authenticate(
        credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(auth)],
    ):
        if not credentials or not compare_digest(
            credentials.credentials.encode(), api_key.encode()
        ):
            raise HTTPException(401, "Invalid bearer token", headers={"WWW-Authenticate": "Bearer"})

    api = APIRouter(prefix="/v1", dependencies=[Depends(authenticate)])

    @app.exception_handler(KeyError)
    async def missing(request, exc):
        return JSONResponse({"detail": "Resource not found"}, 404)

    @app.exception_handler(PermissionError)
    async def forbidden(request, exc):
        return JSONResponse({"detail": "Operation not allowed"}, 403)

    @app.exception_handler(LifecycleError)
    async def conflict(request, exc):
        return JSONResponse({"detail": str(exc)}, 409)

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        return JSONResponse(
            {
                "detail": [
                    {"loc": e["loc"], "type": e["type"], "msg": e["msg"]} for e in exc.errors()
                ]
            },
            422,
        )

    @app.get("/healthz")
    async def health(rt: Runtime):
        rt.repo.db.execute("SELECT 1")
        return {"status": "ok"}

    @app.get("/metrics", response_class=PlainTextResponse, dependencies=[Depends(authenticate)])
    async def scrape(rt: Runtime):
        return PlainTextResponse(
            render(rt.observability.metrics()), media_type="text/plain; version=0.0.4"
        )

    def describe(rt: Runtime, name: str) -> AgentInfo:
        agent = agents[name]
        spec = agent.spec if isinstance(agent, ModelAgent) else None
        return AgentInfo(
            name=name,
            version=spec.version if spec else agent.version,
            description=spec.description if spec else "",
            provider=spec.model.provider if spec else None,
            model=spec.model.name if spec else None,
            tools=list(agent.tools),
            subagents=agent.subagents,
            entrypoint=name in allowed,
            can_start=name in allowed and not rt.repo.http_paused(name),
        )

    @api.get("/agent-options")
    async def agent_options() -> AgentOptions:
        if agents_dir is None or default_model is None:
            return AgentOptions(
                enabled=False,
                tools=[],
                skills=[],
                skill_details=[],
                default_provider=None,
                default_model=None,
                models=[],
            )
        catalog = sorted(live_skills.catalog(), key=lambda item: item.name)
        models = list(dict.fromkeys([default_model.name, *suggested_models]))
        return AgentOptions(
            enabled=True,
            tools=[
                ToolOption(
                    name=name,
                    description=tool.description or "",
                    write=tool.write,
                    requires_approval=tool.gated,
                    source=tool.source,
                )
                for name, tool in sorted(live_tools.items())
            ],
            skills=[item.name for item in catalog],
            skill_details=[
                SkillOption(
                    name=item.name,
                    description=item.description,
                    version=item.version,
                    requires_tools=list(item.requires.tools),
                )
                for item in catalog
            ],
            default_provider=default_model.provider,
            default_model=default_model.name,
            models=models,
        )

    def _bump_version(current: str) -> str:
        parts = current.split(".")
        if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
            return f"{parts[0]}.{int(parts[1]) + 1}"
        if current.isdigit():
            return str(int(current) + 1)
        return f"{current}.1"

    def _write_agent_files(target_dir: Path, spec: AgentSpec) -> None:
        target_dir.mkdir(parents=True, exist_ok=True)
        (target_dir / "instructions.md").write_text(spec.instructions + "\n", encoding="utf-8")
        ctx_payload: dict = {
            "max_tokens": spec.context.max_tokens,
            "history_turns": spec.context.history_turns,
            "tool_rounds": spec.context.tool_rounds,
        }
        if spec.context.memory_items:
            ctx_payload["memory_items"] = spec.context.memory_items
        yaml_payload: dict = {
            "name": spec.name,
            "version": spec.version,
            "description": spec.description,
            "instructions": "instructions.md",
            "model": spec.model.model_dump(mode="json"),
            "tools": list(spec.tools),
            "context": ctx_payload,
        }
        if spec.skills:
            yaml_payload["skills"] = list(spec.skills)
        if spec.subagents:
            yaml_payload["subagents"] = list(spec.subagents)
        if spec.permissions != Permissions():
            yaml_payload["permissions"] = spec.permissions.model_dump(mode="json")
        (target_dir / "agent.yaml").write_text(
            yaml.safe_dump(yaml_payload, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )

    @api.post("/agents", status_code=201)
    async def create_agent_role(body: CreateAgent, rt: Runtime) -> AgentInfo:
        if agents_dir is None or default_model is None:
            raise PermissionError
        if body.name in agents:
            raise LifecycleError(f"Agent already exists: {body.name}")
        root = Path(agents_dir).resolve()
        target_dir = (root / body.name).resolve()
        if target_dir.parent != root:
            raise ValueError("Invalid agent name")
        if target_dir.exists():
            raise LifecycleError(f"Agent directory already exists: {body.name}")
        model_data = default_model.model_dump(mode="json")
        if body.model_name:
            model_data["name"] = body.model_name.strip()
        if body.temperature is not None:
            model_data["temperature"] = body.temperature
        model_data["max_output_tokens"] = body.max_output_tokens
        model = ModelSpec.model_validate(model_data)
        max_tokens = max(16384, model.max_output_tokens * 2)
        context = ContextSpec(max_tokens=max_tokens, history_turns=6, tool_rounds=6)
        spec = AgentSpec(
            name=body.name,
            version="1.0",
            description=body.description.strip(),
            instructions=body.instructions.strip(),
            model=model,
            tools=body.tools,
            skills=body.skills,
            context=context,
        )
        try:
            new_agent = build_agent(
                spec,
                providers=providers,
                tools=live_tools,
                skills=live_skills,
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        _write_agent_files(target_dir, spec)
        agents[spec.name] = new_agent
        rt.register_agent(spec.name, new_agent)
        if spec.name not in policy.deny_agents:
            allowed.add(spec.name)
        return describe(rt, spec.name)

    @api.get("/agents/{name}/config")
    async def get_agent_config(name: str) -> AgentConfigView:
        if name not in agents:
            raise KeyError(name)
        agent = agents[name]
        if not isinstance(agent, ModelAgent):
            raise PermissionError
        spec = agent.spec
        return AgentConfigView(
            name=spec.name,
            version=spec.version,
            description=spec.description,
            instructions=spec.instructions,
            model_name=spec.model.name,
            temperature=spec.model.temperature,
            max_output_tokens=spec.model.max_output_tokens,
            tools=list(spec.tools),
            skills=list(spec.skills),
        )

    @api.put("/agents/{name}")
    async def update_agent_role(name: str, body: UpdateAgent, rt: Runtime) -> AgentInfo:
        if agents_dir is None or default_model is None:
            raise PermissionError
        if name not in agents:
            raise KeyError(name)
        existing = agents[name]
        if not isinstance(existing, ModelAgent):
            raise PermissionError
        if _has_active_runs(rt, name):
            raise LifecycleError(f"Agent has active runs and cannot be modified: {name}")
        root = Path(agents_dir).resolve()
        target_dir = (root / name).resolve()
        if target_dir.parent != root:
            raise ValueError("Invalid agent name")
        model_data = existing.spec.model.model_dump(mode="json")
        if body.model_name:
            model_data["name"] = body.model_name.strip()
        if body.temperature is not None:
            model_data["temperature"] = body.temperature
        else:
            model_data.pop("temperature", None)
        model_data["max_output_tokens"] = body.max_output_tokens
        model = ModelSpec.model_validate(model_data)
        max_tokens = max(existing.spec.context.max_tokens, model.max_output_tokens * 2)
        context = ContextSpec(
            max_tokens=max_tokens,
            memory_items=existing.spec.context.memory_items,
            history_turns=existing.spec.context.history_turns,
            tool_rounds=existing.spec.context.tool_rounds,
        )
        spec = AgentSpec(
            name=name,
            version=_bump_version(existing.spec.version),
            description=body.description.strip(),
            instructions=body.instructions.strip(),
            model=model,
            tools=body.tools,
            skills=body.skills,
            subagents=existing.spec.subagents,
            permissions=existing.spec.permissions,
            context=context,
        )
        try:
            updated_agent = build_agent(
                spec,
                providers=providers,
                tools=live_tools,
                skills=live_skills,
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        _write_agent_files(target_dir, spec)
        agents[name] = updated_agent
        rt.update_agent(name, updated_agent)
        return describe(rt, name)

    @api.delete("/agents/{name}", status_code=204)
    async def delete_agent_role(name: str, rt: Runtime):
        if agents_dir is None or default_model is None:
            raise PermissionError
        if name not in agents:
            raise KeyError(name)
        if _has_active_runs(rt, name):
            raise LifecycleError(f"Agent has active runs and cannot be deleted: {name}")
        root = Path(agents_dir).resolve()
        target_dir = (root / name).resolve()
        if target_dir.parent != root:
            raise ValueError("Invalid agent name")
        del agents[name]
        allowed.discard(name)
        rt.unregister_agent(name)
        if target_dir.exists() and target_dir.is_dir():
            shutil.rmtree(target_dir)

    @api.get("/agents")
    async def list_agents(rt: Runtime) -> list[AgentInfo]:
        return [describe(rt, name) for name in agents]

    @api.get("/agents/{name}")
    async def get_agent(name: str, rt: Runtime) -> AgentInfo:
        return describe(rt, name)

    @api.put("/agents/{name}/availability")
    async def availability(name: str, body: Availability, rt: Runtime) -> AgentInfo:
        """Pause or reopen new HTTP tasks and starts, without changing active runs."""
        if name not in agents:
            raise KeyError(name)
        if name not in allowed:
            raise PermissionError
        with rt.lifecycle.atomic():
            rt.repo.set_http_paused(name, not body.enabled)
        return describe(rt, name)

    def check_entry(rt: Runtime, name: str):
        if name not in agents:
            raise KeyError(name)
        if name not in allowed:
            raise PermissionError

        if rt.repo.http_paused(name):
            raise LifecycleError("HTTP entry point is paused")

    @api.post("/tasks", status_code=201)
    async def create_task(body: CreateTask, rt: Runtime) -> Task:
        check_entry(rt, body.agent)
        return await rt.tasks.create(**body.model_dump())

    @api.get("/tasks")
    async def list_tasks(
        rt: Runtime,
        workspace_id: str | None = None,
        session_id: str | None = None,
        limit: Limit = 100,
        offset: Offset = 0,
    ) -> list[Task]:
        return rt.repo.tasks(
            workspace_id=workspace_id,
            session_id=session_id,
            limit=limit,
            offset=offset,
        )

    @api.get("/tasks/{task_id}")
    async def get_task(task_id: str, rt: Runtime) -> Task:
        return await rt.tasks.get(task_id)

    @api.post("/tasks/{task_id}/runs", status_code=202)
    async def start_run(task_id: str, rt: Runtime) -> RunView:
        check_entry(rt, (await rt.tasks.get(task_id)).agent)
        return RunView.model_validate(await rt.runs.start(task_id))

    @api.post("/tasks/{task_id}/rerun", status_code=202)
    async def rerun(task_id: str, rt: Runtime) -> RunView:
        check_entry(rt, (await rt.tasks.get(task_id)).agent)
        return RunView.model_validate(await rt.tasks.rerun(task_id))

    @api.get("/runs")
    async def list_runs(
        rt: Runtime,
        task_id: str | None = None,
        workspace_id: str | None = None,
        status: RunStatus | None = None,
        limit: Limit = 100,
        offset: Offset = 0,
    ) -> list[RunView]:
        return [
            RunView.model_validate(r)
            for r in rt.repo.runs(
                task_id=task_id,
                workspace_id=workspace_id,
                status=status,
                limit=limit,
                offset=offset,
            )
        ]

    @api.get("/runs/{run_id}")
    async def get_run(run_id: str, rt: Runtime) -> RunView:
        return RunView.model_validate(await rt.runs.get(run_id))

    @api.get("/pending")
    async def pending(
        rt: Runtime,
        workspace_id: str | None = None,
        limit: Limit = 100,
        offset: Offset = 0,
    ) -> list[RunView]:
        """Actionable approval and reconciliation requests, excluding waiting parents."""
        return [
            RunView.model_validate(r)
            for r in rt.repo.runs(
                pending=True,
                workspace_id=workspace_id,
                limit=limit,
                offset=offset,
            )
        ]

    @api.get("/runs/{run_id}/pending")
    async def pending_tree(run_id: str, rt: Runtime) -> list[RunView]:
        return [RunView.model_validate(r) for r in await rt.supervisor.pending(run_id)]

    async def join(rt: AgentRuntime, root_id: str):
        try:
            await rt.runs.wait(root_id)
        except Exception:
            logger.exception("Cannot join run %s", root_id)

    def follow(rt: AgentRuntime, run: Run, *, recovering: bool = False) -> RunView:
        # The HTTP client can disconnect without interrupting the child or the parent join.
        if run.root_run_id or recovering:
            app.state.watchers.create_task(join(rt, run.root_run_id or run.id))
        return RunView.model_validate(run)

    @api.post("/runs/{run_id}/resume", status_code=202)
    async def resume(run_id: str, body: Approval, rt: Runtime) -> RunView:
        return follow(rt, await rt.runs.resume(run_id, **body.model_dump()))

    @api.post("/runs/{run_id}/reconcile", status_code=202)
    async def reconcile(run_id: str, body: Receipt, rt: Runtime) -> RunView:
        return follow(rt, await rt.runs.reconcile(run_id, **body.model_dump()))

    @api.post("/runs/{run_id}/recover", status_code=202)
    async def recover(run_id: str, rt: Runtime) -> RunView:
        return follow(rt, await rt.runs.recover(run_id), recovering=True)

    @api.post("/runs/{run_id}/cancel")
    async def cancel(run_id: str, rt: Runtime) -> RunView:
        return follow(rt, await rt.runs.cancel(run_id))

    @api.get("/runs/{run_id}/messages")
    async def messages(run_id: str, rt: Runtime) -> list[AgentMessage]:
        return await rt.supervisor.messages(run_id)

    @api.get("/runs/{run_id}/trace")
    async def trace(run_id: str, rt: Runtime) -> Trace:
        return rt.observability.trace(run_id)

    @api.get("/runs/{run_id}/usage")
    async def tree_usage(run_id: str, rt: Runtime) -> UsageReport:
        return rt.observability.usage(run_id)

    @api.get("/usage")
    async def usage(rt: Runtime, workspace_id: str | None = None) -> UsageReport:
        return rt.observability.usage(workspace_id=workspace_id)

    @api.get("/metrics")
    async def metrics(rt: Runtime) -> Metrics:
        return rt.observability.metrics()

    @api.get("/runs/{run_id}/events")
    async def events(
        run_id: str, rt: Runtime, after: Offset = 0, tree: bool = False, limit: Limit = 100
    ) -> list[AgentEvent]:
        await rt.runs.get(run_id)
        return rt.events.history(run_id, after=after, tree=tree, limit=limit)

    @api.get(
        "/runs/{run_id}/stream",
        response_class=EventSourceResponse,
        responses={200: {"content": {"text/event-stream": {}}}},
    )
    async def stream(
        run_id: str,
        rt: Runtime,
        last_event_id: Annotated[
            int | None, Header(alias="Last-Event-ID", ge=0, le=2**63 - 1)
        ] = None,
        after: Offset = 0,
        tree: bool = False,
    ):
        await rt.runs.get(run_id)

        async def replay():
            async for event in rt.events.stream(
                run_id, after=max(after, last_event_id or 0), tree=tree
            ):
                yield {
                    "id": str(event.sequence),
                    "event": event.event_type,
                    "data": event.model_dump_json(),
                }

        return EventSourceResponse(replay(), ping=15, send_timeout=30)

    @app.exception_handler(FileExistsError)
    async def exists(request, exc):
        return JSONResponse({"detail": "File already exists"}, 409)

    @app.exception_handler(FileNotFoundError)
    async def no_file(request, exc):
        return JSONResponse({"detail": "File not found"}, 404)

    @app.exception_handler(ValueError)
    async def invalid_value(request, exc):
        return JSONResponse({"detail": "Invalid value or file path"}, 422)

    api.include_router(marketplace_router(marketplace))
    api.include_router(evaluation_router(check_entry))
    api.include_router(router)
    app.include_router(api)
    if console_dir is not None:
        app.mount("/console", StaticFiles(directory=console_dir, html=True), name="console")
    return app
