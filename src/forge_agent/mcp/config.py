"""Declarative mcp.yaml configuration loader and saver."""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path
from typing import Annotated, Literal, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from forge_agent.agents.spec import _RoleLoader
from forge_agent.mcp.manager import MCPClientManager

_ENV_PATTERN = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-(.*?))?\}")
_NAME_PATTERN = r"^[a-zA-Z0-9_-]{1,64}$"


def expand_template(value: str, *, root: Path | None = None) -> str:
    """Expand ${VAR}, ${VAR:-default}, ${PYTHON} and ${ROOT} placeholders at connect time."""

    def replace(match: re.Match[str]) -> str:
        key, default = match.group(1), match.group(2)
        if key == "PYTHON":
            return sys.executable
        if key == "ROOT" and root is not None:
            return str(root)
        env_val = os.environ.get(key)
        if env_val is not None and env_val != "":
            return env_val
        if default is not None:
            return default
        raise ValueError(f"Missing environment variable for MCP config: {key}")

    return _ENV_PATTERN.sub(replace, value)


class MCPServerConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", str_strip_whitespace=True)

    name: Annotated[str, Field(pattern=_NAME_PATTERN)]
    display_name: str = ""
    description: str = ""
    category: str = "通用"
    transport: Literal["stdio", "http"] = "stdio"
    enabled: bool = True
    builtin: bool = False
    command: str | None = None
    args: tuple[str, ...] = ()
    env: dict[str, str] = Field(default_factory=dict)
    url: str | None = None
    headers: dict[str, str] = Field(default_factory=dict)
    read_only: tuple[str, ...] = ()
    internal_writes: tuple[str, ...] = ()
    version: str = Field(default="1", min_length=1)
    timeout_seconds: float | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def validate_transport(self) -> Self:
        if self.transport == "stdio":
            if not self.command:
                raise ValueError("stdio MCP server requires a non-empty command")
            if self.url is not None:
                raise ValueError("stdio MCP server cannot set url")
        elif self.transport == "http":
            if not self.url:
                raise ValueError("http MCP server requires a non-empty url")
            if self.command is not None or self.args:
                raise ValueError("http MCP server cannot set command or args")
        return self

    def to_yaml_dict(self) -> dict:
        data: dict = {
            "display_name": self.display_name or self.name,
            "description": self.description,
            "category": self.category,
            "transport": self.transport,
            "enabled": self.enabled,
        }
        if self.builtin:
            data["builtin"] = True
        if self.transport == "stdio":
            data["command"] = self.command
            if self.args:
                data["args"] = list(self.args)
            if self.env:
                data["env"] = dict(self.env)
        else:
            data["url"] = self.url
            if self.headers:
                data["headers"] = dict(self.headers)
        if self.read_only:
            data["read_only"] = list(self.read_only)
        if self.internal_writes:
            data["internal_writes"] = list(self.internal_writes)
        if self.version != "1":
            data["version"] = self.version
        if self.timeout_seconds is not None:
            data["timeout_seconds"] = self.timeout_seconds
        return data

    async def connect(
        self, manager: MCPClientManager, *, root: Path | None = None
    ) -> tuple[str, ...]:
        if self.transport == "stdio":
            assert self.command is not None
            raw_cmd = expand_template(self.command, root=root)
            command = sys.executable if raw_cmd in ("python", "python3") else raw_cmd
            args = [expand_template(arg, root=root) for arg in self.args]
            merged_env: dict[str, str] | None = None
            if self.env:
                merged_env = dict(os.environ)
                for key, val in self.env.items():
                    merged_env[key] = expand_template(val, root=root)
            return await manager.connect_stdio(
                self.name,
                command=command,
                args=args,
                env=merged_env,
                read_only=self.read_only,
                internal_writes=self.internal_writes,
                version=self.version,
                timeout_seconds=self.timeout_seconds,
            )
        assert self.url is not None
        url = expand_template(self.url, root=root)
        headers = {k: expand_template(v, root=root) for k, v in self.headers.items()} or None
        return await manager.connect_http(
            self.name,
            url=url,
            headers=headers,
            read_only=self.read_only,
            internal_writes=self.internal_writes,
            version=self.version,
            timeout_seconds=self.timeout_seconds,
        )


class MCPConfigFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    servers: dict[str, MCPServerConfig] = Field(default_factory=dict)

    @classmethod
    def load(cls, path: str | Path) -> Self:
        file_path = Path(path)
        if not file_path.is_file():
            return cls()
        raw = yaml.load(file_path.read_text(encoding="utf-8"), Loader=_RoleLoader)
        if raw is None:
            return cls()
        if not isinstance(raw, dict):
            raise TypeError("Expected a YAML mapping in mcp.yaml")
        raw_servers = raw.get("servers", {})
        if raw_servers is None:
            raw_servers = {}
        if not isinstance(raw_servers, dict):
            raise TypeError("Expected 'servers' to be a mapping in mcp.yaml")
        parsed: dict[str, MCPServerConfig] = {}
        for name, item in raw_servers.items():
            if not isinstance(item, dict):
                raise TypeError(f"Expected mapping for MCP server '{name}'")
            payload = dict(item)
            payload.setdefault("name", name)
            if payload["name"] != name:
                raise ValueError(f"MCP server key '{name}' does not match name '{payload['name']}'")
            parsed[name] = MCPServerConfig.model_validate(payload)
        return cls(servers=parsed)

    def save(self, path: str | Path) -> None:
        file_path = Path(path)
        file_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "servers": {name: cfg.to_yaml_dict() for name, cfg in self.servers.items()},
        }
        text = yaml.safe_dump(payload, allow_unicode=True, sort_keys=False)
        tmp = file_path.with_suffix(file_path.suffix + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(file_path)
