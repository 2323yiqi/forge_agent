"""Marketplace API & runtime controller uniting pluggable MCP servers and Skills."""

from __future__ import annotations

import logging
import shutil
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Annotated, Literal

import yaml
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, StrictBool

from forge_agent.agents.factory import ModelAgent, build_agent
from forge_agent.agents.spec import AgentSpec
from forge_agent.engine.contracts import Agent
from forge_agent.governance.policy import Governance
from forge_agent.kernel.lifecycle.transitions import LifecycleError
from forge_agent.kernel.runtime import AgentRuntime
from forge_agent.mcp.config import MCPConfigFile, MCPServerConfig
from forge_agent.mcp.manager import MCPClientManager
from forge_agent.models.base import ModelProvider
from forge_agent.service.contracts import Command, NonBlank, ToolOption
from forge_agent.service.resources import Runtime
from forge_agent.skills.registry import Skill, SkillRegistry
from forge_agent.tools.registry import ToolRegistry

logger = logging.getLogger(__name__)

_NAME = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")]
_SECRET_TOKENS = ("token", "key", "secret", "auth", "password", "cookie")
_MASK = "******"


def _is_sensitive_key(key: str) -> bool:
    lower = key.lower()
    return any(word in lower for word in _SECRET_TOKENS)


def _mask_mapping(values: Mapping[str, str]) -> dict[str, str]:
    masked: dict[str, str] = {}
    for key, val in values.items():
        if "${" in val or not _is_sensitive_key(key):
            masked[key] = val
        else:
            masked[key] = _MASK
    return masked


def _merge_masked(incoming: Mapping[str, str], existing: Mapping[str, str]) -> dict[str, str]:
    merged: dict[str, str] = {}
    for key, val in incoming.items():
        if val == _MASK and key in existing:
            merged[key] = existing[key]
        else:
            merged[key] = val
    return merged


def _tool_option(name: str, tool) -> ToolOption:
    return ToolOption(
        name=name,
        description=tool.description or "",
        write=tool.write,
        requires_approval=tool.gated,
        source=tool.source,
    )


class MCPServerView(BaseModel):
    name: str
    display_name: str
    description: str
    category: str
    transport: Literal["stdio", "http"]
    enabled: bool
    builtin: bool
    connected: bool
    status: Literal["connected", "disabled", "error"]
    error: str | None = None
    command: str | None = None
    args: list[str] = Field(default_factory=list)
    env: dict[str, str] = Field(default_factory=dict)
    url: str | None = None
    headers: dict[str, str] = Field(default_factory=dict)
    read_only: list[str] = Field(default_factory=list)
    internal_writes: list[str] = Field(default_factory=list)
    version: str = "1"
    timeout_seconds: float | None = None
    tools: list[ToolOption] = Field(default_factory=list)
    used_by_agents: list[str] = Field(default_factory=list)


class SkillStoreView(BaseModel):
    name: str
    description: str
    version: str
    requires_tools: list[str] = Field(default_factory=list)
    missing_tools: list[str] = Field(default_factory=list)
    resources: list[str] = Field(default_factory=list)
    instructions: str
    ready: bool
    used_by_agents: list[str] = Field(default_factory=list)


class MarketplaceView(BaseModel):
    enabled: bool
    mcp_enabled: bool
    skills_enabled: bool
    mcp_servers: list[MCPServerView] = Field(default_factory=list)
    skills: list[SkillStoreView] = Field(default_factory=list)
    builtin_tools: list[ToolOption] = Field(default_factory=list)


class UpsertMCPServer(Command):
    display_name: str = ""
    description: str = ""
    category: str = "通用"
    transport: Literal["stdio", "http"] = "stdio"
    enabled: StrictBool = True
    command: str | None = None
    args: tuple[str, ...] = ()
    env: dict[str, str] = Field(default_factory=dict)
    url: str | None = None
    headers: dict[str, str] = Field(default_factory=dict)
    read_only: tuple[str, ...] = ()
    internal_writes: tuple[str, ...] = ()
    version: NonBlank = "1"
    timeout_seconds: float | None = Field(default=None, gt=0)


class CreateMCPServer(UpsertMCPServer):
    name: _NAME


class ToggleMCPServer(Command):
    enabled: StrictBool


class UpsertSkill(Command):
    description: NonBlank
    version: NonBlank = "1.0"
    requires_tools: tuple[_NAME, ...] = ()
    instructions: NonBlank


class CreateSkill(UpsertSkill):
    name: _NAME


class MarketplaceController:
    """Coordinate mcp.yaml, live MCP sessions, dynamic Skills, and agent re-binding."""

    def __init__(
        self,
        *,
        tool_registry: ToolRegistry,
        skill_registry: SkillRegistry,
        agents: dict[str, Agent | ModelAgent],
        allowed: set[str],
        policy: Governance,
        has_active_runs: Callable[[AgentRuntime, str], bool],
        mcp_config_path: str | Path | None = None,
        skills_dir: str | Path | None = None,
        agents_dir: str | Path | None = None,
        providers: Mapping[str, ModelProvider] | None = None,
        discover_agents_on_startup: bool = False,
        only_agents: set[str] | None = None,
    ):
        self.tool_registry = tool_registry
        self.skill_registry = skill_registry
        self.agents = agents
        self.allowed = allowed
        self.policy = policy
        self.has_active_runs = has_active_runs
        self.mcp_config_path = Path(mcp_config_path) if mcp_config_path is not None else None
        self.mcp_root = (
            self.mcp_config_path.resolve().parent if self.mcp_config_path is not None else None
        )
        self.skills_dir = Path(skills_dir) if skills_dir is not None else None
        self.agents_dir = Path(agents_dir) if agents_dir is not None else None
        self.providers = providers
        self.discover_agents_on_startup = discover_agents_on_startup
        self.only_agents = set(only_agents) if only_agents is not None else None

        self.mcp_config = (
            MCPConfigFile.load(self.mcp_config_path)
            if self.mcp_config_path is not None
            else MCPConfigFile()
        )
        self.mcp_manager = MCPClientManager(self.tool_registry)
        self.mcp_errors: dict[str, str] = {}

    async def startup(self) -> None:
        """Connect enabled MCP servers and optionally discover ready agents."""
        for cfg in self.mcp_config.servers.values():
            if not cfg.enabled:
                continue
            await self._try_connect(cfg)
        if self.discover_agents_on_startup and self.agents_dir is not None:
            self._discover_into(rt=None)

    async def _try_connect(self, cfg: MCPServerConfig) -> bool:
        try:
            await cfg.connect(self.mcp_manager, root=self.mcp_root)
            self.mcp_errors.pop(cfg.name, None)
            return True
        except Exception as exc:  # noqa: BLE001 -- keep service up when one MCP server fails
            logger.warning("连接 MCP 服务 %s 失败: %s", cfg.name, exc)
            self.mcp_errors[cfg.name] = f"{type(exc).__name__}: {exc}"
            return False

    def _discover_into(self, rt: AgentRuntime | None) -> list[str]:
        """Load any ready YAML agents from agents_dir not yet registered."""
        if self.agents_dir is None or not self.agents_dir.is_dir():
            return []
        added: list[str] = []
        for config in sorted(self.agents_dir.glob("*/agent.yaml")):
            try:
                spec = AgentSpec.load(config)
            except (OSError, TypeError, ValueError, yaml.YAMLError) as exc:
                logger.warning("跳过无效角色配置 %s: %s", config, exc)
                continue
            if self.only_agents is not None and spec.name not in self.only_agents:
                continue
            if spec.name in self.agents:
                continue
            try:
                agent = build_agent(
                    spec,
                    providers=self.providers,
                    tools=self.tool_registry,
                    skills=self.skill_registry,
                )
            except ValueError as exc:
                logger.info("跳过未就绪角色 %s (%s): %s", spec.name, config.parent.name, exc)
                continue
            self.agents[spec.name] = agent
            if rt is not None:
                rt.register_agent(spec.name, agent)
            if spec.name not in self.policy.deny_agents:
                self.allowed.add(spec.name)
            added.append(spec.name)
        # Keep non-subagent entrypoints clean when discovering at startup
        if rt is None:
            subagents = {name for agent in self.agents.values() for name in agent.subagents}
            self.allowed.difference_update(subagents)
        return added

    def _agents_using_mcp(self, server_name: str) -> list[str]:
        prefix = f"{server_name}__"
        owned = set(self.mcp_manager.server_tools(server_name))
        result: list[str] = []
        for agent_name, agent in self.agents.items():
            if any(
                t in owned or t.startswith(prefix) or tool.source.startswith(f"mcp:{server_name}:")
                for t, tool in agent.tools.items()
            ):
                result.append(agent_name)
        return sorted(result)

    def _agents_using_skill(self, skill_name: str) -> list[str]:
        result: list[str] = []
        for agent_name, agent in self.agents.items():
            if isinstance(agent, ModelAgent) and skill_name in agent.skills:
                result.append(agent_name)
        return sorted(result)

    def _sync_agents(self, rt: AgentRuntime, *, unload_broken: bool = False) -> None:
        """Rebind idle agents with live MCP/Skill objects and load newly satisfied YAML agents."""
        for name in list(self.agents):
            existing = self.agents[name]
            if not isinstance(existing, ModelAgent):
                continue
            if self.has_active_runs(rt, name):
                continue
            try:
                rebuilt = build_agent(
                    existing.spec,
                    providers=self.providers,
                    tools=self.tool_registry,
                    skills=self.skill_registry,
                )
            except ValueError:
                if (
                    unload_broken
                    and self.agents_dir is not None
                    and (self.agents_dir / name / "agent.yaml").is_file()
                ):
                    del self.agents[name]
                    self.allowed.discard(name)
                    rt.unregister_agent(name)
                continue
            self.agents[name] = rebuilt
            rt.update_agent(name, rebuilt)
        self._discover_into(rt=rt)

    def _mcp_view(self, cfg: MCPServerConfig) -> MCPServerView:
        connected = self.mcp_manager.is_connected(cfg.name)
        error = self.mcp_errors.get(cfg.name)
        if not cfg.enabled:
            status: Literal["connected", "disabled", "error"] = "disabled"
        elif connected:
            status = "connected"
        else:
            status = "error"
        tools = [
            _tool_option(name, self.tool_registry[name])
            for name in self.mcp_manager.server_tools(cfg.name)
            if name in self.tool_registry
        ]
        return MCPServerView(
            name=cfg.name,
            display_name=cfg.display_name or cfg.name,
            description=cfg.description,
            category=cfg.category,
            transport=cfg.transport,
            enabled=cfg.enabled,
            builtin=cfg.builtin,
            connected=connected,
            status=status,
            error=error,
            command=cfg.command,
            args=list(cfg.args),
            env=_mask_mapping(cfg.env),
            url=cfg.url,
            headers=_mask_mapping(cfg.headers),
            read_only=list(cfg.read_only),
            internal_writes=list(cfg.internal_writes),
            version=cfg.version,
            timeout_seconds=cfg.timeout_seconds,
            tools=tools,
            used_by_agents=self._agents_using_mcp(cfg.name),
        )

    def _skill_view(self, skill: Skill) -> SkillStoreView:
        meta = skill.metadata
        missing = sorted(t for t in meta.requires.tools if t not in self.tool_registry)
        return SkillStoreView(
            name=meta.name,
            description=meta.description,
            version=meta.version,
            requires_tools=list(meta.requires.tools),
            missing_tools=missing,
            resources=list(meta.resources),
            instructions=skill.instructions(),
            ready=len(missing) == 0,
            used_by_agents=self._agents_using_skill(meta.name),
        )

    def view(self) -> MarketplaceView:
        mcp_views = [
            self._mcp_view(cfg)
            for _, cfg in sorted(self.mcp_config.servers.items(), key=lambda kv: kv[0])
        ]
        skill_views = [
            self._skill_view(skill)
            for skill in sorted(self.skill_registry.skills(), key=lambda s: s.metadata.name)
        ]
        builtin_tools = [
            _tool_option(name, tool)
            for name, tool in sorted(self.tool_registry.items())
            if tool.source == "local"
        ]
        mcp_enabled = self.mcp_config_path is not None
        skills_enabled = self.skills_dir is not None
        return MarketplaceView(
            enabled=mcp_enabled or skills_enabled,
            mcp_enabled=mcp_enabled,
            skills_enabled=skills_enabled,
            mcp_servers=mcp_views,
            skills=skill_views,
            builtin_tools=builtin_tools,
        )

    def _save_mcp(self) -> None:
        if self.mcp_config_path is None:
            raise PermissionError
        self.mcp_config.save(self.mcp_config_path)

    def _write_skill_file(
        self,
        name: str,
        description: str,
        version: str,
        requires_tools: tuple[str, ...],
        instructions: str,
        resources: tuple[str, ...] = (),
    ) -> Skill:
        if self.skills_dir is None:
            raise PermissionError
        root = self.skills_dir.resolve()
        root.mkdir(parents=True, exist_ok=True)
        target_dir = (root / name).resolve()
        if target_dir.parent != root:
            raise HTTPException(422, "Invalid skill name")
        target_dir.mkdir(parents=True, exist_ok=True)
        frontmatter: dict = {
            "name": name,
            "description": description.strip(),
            "version": version.strip(),
        }
        if requires_tools:
            frontmatter["requires"] = {"tools": list(requires_tools)}
        if resources:
            frontmatter["resources"] = list(resources)
        header = yaml.safe_dump(frontmatter, allow_unicode=True, sort_keys=False).strip()
        content = f"---\n{header}\n---\n\n{instructions.strip()}\n"
        (target_dir / "SKILL.md").write_text(content, encoding="utf-8")
        return Skill.load(target_dir)


def marketplace_router(controller: MarketplaceController) -> APIRouter:
    router = APIRouter(prefix="/marketplace")

    @router.get("")
    async def get_marketplace() -> MarketplaceView:
        return controller.view()

    @router.post("/mcp", status_code=201)
    async def create_mcp(body: CreateMCPServer, rt: Runtime) -> MCPServerView:
        if controller.mcp_config_path is None:
            raise PermissionError
        if body.name in controller.mcp_config.servers:
            raise LifecycleError(f"MCP server already exists: {body.name}")
        try:
            cfg = MCPServerConfig.model_validate(body.model_dump())
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        controller.mcp_config.servers[cfg.name] = cfg
        controller._save_mcp()
        if cfg.enabled:
            await controller._try_connect(cfg)
            controller._sync_agents(rt)
        return controller._mcp_view(cfg)

    @router.put("/mcp/{name}")
    async def update_mcp(name: str, body: UpsertMCPServer, rt: Runtime) -> MCPServerView:
        if controller.mcp_config_path is None:
            raise PermissionError
        if name not in controller.mcp_config.servers:
            raise KeyError(name)
        existing = controller.mcp_config.servers[name]
        using = controller._agents_using_mcp(name)
        if any(controller.has_active_runs(rt, agent) for agent in using):
            raise LifecycleError(f"MCP server has agents with active runs: {name}")
        payload = body.model_dump()
        payload["name"] = name
        payload["builtin"] = existing.builtin
        payload["env"] = _merge_masked(payload["env"], existing.env)
        payload["headers"] = _merge_masked(payload["headers"], existing.headers)
        try:
            cfg = MCPServerConfig.model_validate(payload)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        if controller.mcp_manager.is_connected(name):
            await controller.mcp_manager.disconnect(name)
        controller.mcp_errors.pop(name, None)
        controller.mcp_config.servers[name] = cfg
        controller._save_mcp()
        if cfg.enabled:
            await controller._try_connect(cfg)
            controller._sync_agents(rt)
        else:
            controller._sync_agents(rt, unload_broken=True)
        return controller._mcp_view(cfg)

    @router.post("/mcp/{name}/toggle")
    async def toggle_mcp(name: str, body: ToggleMCPServer, rt: Runtime) -> MCPServerView:
        if controller.mcp_config_path is None:
            raise PermissionError
        if name not in controller.mcp_config.servers:
            raise KeyError(name)
        existing = controller.mcp_config.servers[name]
        if not body.enabled:
            using = controller._agents_using_mcp(name)
            if any(controller.has_active_runs(rt, agent) for agent in using):
                raise LifecycleError(f"MCP server has agents with active runs: {name}")
            if (
                using
                and controller.agents_dir is None
            ):
                raise LifecycleError(f"MCP server is used by agents: {', '.join(using)}")
            if controller.mcp_manager.is_connected(name):
                await controller.mcp_manager.disconnect(name)
            controller.mcp_errors.pop(name, None)
            cfg = existing.model_copy(update={"enabled": False})
            controller.mcp_config.servers[name] = cfg
            controller._save_mcp()
            controller._sync_agents(rt, unload_broken=True)
            return controller._mcp_view(cfg)

        cfg = existing.model_copy(update={"enabled": True})
        controller.mcp_config.servers[name] = cfg
        controller._save_mcp()
        if not controller.mcp_manager.is_connected(name):
            await controller._try_connect(cfg)
        controller._sync_agents(rt)
        return controller._mcp_view(cfg)

    @router.post("/mcp/{name}/reconnect")
    async def reconnect_mcp(name: str, rt: Runtime) -> MCPServerView:
        if controller.mcp_config_path is None:
            raise PermissionError
        if name not in controller.mcp_config.servers:
            raise KeyError(name)
        cfg = controller.mcp_config.servers[name]
        using = controller._agents_using_mcp(name)
        if any(controller.has_active_runs(rt, agent) for agent in using):
            raise LifecycleError(f"MCP server has agents with active runs: {name}")
        if controller.mcp_manager.is_connected(name):
            await controller.mcp_manager.disconnect(name)
        if cfg.enabled:
            await controller._try_connect(cfg)
            controller._sync_agents(rt)
        return controller._mcp_view(cfg)

    @router.delete("/mcp/{name}", status_code=204)
    async def delete_mcp(name: str, rt: Runtime):
        if controller.mcp_config_path is None:
            raise PermissionError
        if name not in controller.mcp_config.servers:
            raise KeyError(name)
        using = controller._agents_using_mcp(name)
        if using:
            raise LifecycleError(f"MCP server is still used by agents: {', '.join(using)}")
        if controller.mcp_manager.is_connected(name):
            await controller.mcp_manager.disconnect(name)
        controller.mcp_errors.pop(name, None)
        del controller.mcp_config.servers[name]
        controller._save_mcp()

    @router.post("/skills", status_code=201)
    async def create_skill(body: CreateSkill, rt: Runtime) -> SkillStoreView:
        if controller.skills_dir is None:
            raise PermissionError
        try:
            controller.skill_registry.get(body.name)
        except KeyError:
            pass
        else:
            raise LifecycleError(f"Skill already exists: {body.name}")
        root = controller.skills_dir.resolve()
        target = (root / body.name).resolve()
        if target.parent != root:
            raise HTTPException(422, "Invalid skill name")
        if target.exists():
            raise LifecycleError(f"Skill directory already exists: {body.name}")
        try:
            skill = controller._write_skill_file(
                body.name,
                body.description,
                body.version,
                body.requires_tools,
                body.instructions,
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        controller.skill_registry.register(skill)
        controller._sync_agents(rt)
        return controller._skill_view(skill)

    @router.put("/skills/{name}")
    async def update_skill(name: str, body: UpsertSkill, rt: Runtime) -> SkillStoreView:
        if controller.skills_dir is None:
            raise PermissionError
        existing = controller.skill_registry.get(name)
        using = controller._agents_using_skill(name)
        if any(controller.has_active_runs(rt, agent) for agent in using):
            raise LifecycleError(f"Skill has agents with active runs: {name}")
        try:
            skill = controller._write_skill_file(
                name,
                body.description,
                body.version,
                body.requires_tools,
                body.instructions,
                resources=existing.metadata.resources,
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        controller.skill_registry.upsert(skill)
        controller._sync_agents(rt)
        return controller._skill_view(skill)

    @router.delete("/skills/{name}", status_code=204)
    async def delete_skill(name: str, rt: Runtime):
        if controller.skills_dir is None:
            raise PermissionError
        controller.skill_registry.get(name)
        using = controller._agents_using_skill(name)
        if using:
            raise LifecycleError(f"Skill is still used by agents: {', '.join(using)}")
        controller.skill_registry.unregister(name)
        root = controller.skills_dir.resolve()
        target = (root / name).resolve()
        if target.parent == root and target.exists() and target.is_dir():
            shutil.rmtree(target)

    return router
