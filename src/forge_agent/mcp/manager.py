"""MCP sessions owned by the application, outside LangGraph state."""

import asyncio
import json
import re
from collections.abc import Iterable
from contextlib import AsyncExitStack, suppress
from dataclasses import dataclass
from datetime import timedelta

import httpx
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.exceptions import McpError
from mcp.types import Tool as RemoteTool
from pydantic import AnyUrl

from forge_agent.tools.registry import Tool, ToolRegistry


class MCPToolError(RuntimeError):
    """Remote failure. Server error bodies are not included in lifecycle events."""


def _adapter(
    session: ClientSession, server: str, remote: RemoteTool, *, write: bool, version: str
) -> Tool:
    async def call(arguments, operation_id):
        meta = {"forge/operation_id": operation_id} if operation_id else None
        try:
            result = await session.call_tool(remote.name, arguments, meta=meta)
        except McpError as exc:
            if exc.error.code in (408, -32001):
                raise TimeoutError("MCP request timed out") from None
            raise MCPToolError(f"MCP request failed ({exc.error.code})") from None
        if result.isError:
            raise MCPToolError(f"MCP tool failed: {server}/{remote.name}")
        if result.structuredContent is not None:
            return result.structuredContent
        if len(result.content) == 1 and result.content[0].type == "text":
            return result.content[0].text
        return [
            item.model_dump(mode="json", by_alias=True, exclude_none=True)
            for item in result.content
        ]

    return Tool(
        call,
        write=write,
        description=remote.description or remote.name,
        schema_json=json.dumps(remote.inputSchema, sort_keys=True),
        source=f"mcp:{server}:{version}:{remote.name}",
    )


async def _pages(method, field: str):
    cursor = None
    seen = set()
    while True:
        page = await method(cursor=cursor)
        for item in getattr(page, field):
            yield item
        cursor = page.nextCursor
        if not cursor:
            return
        if cursor in seen:
            raise ValueError("Repeated MCP pagination cursor")
        seen.add(cursor)


@dataclass
class _Connection:
    session: ClientSession
    tools: tuple[str, ...]
    stop: asyncio.Event
    task: asyncio.Task


class MCPClientManager:
    """Manage per-server MCP sessions in dedicated tasks so connect/disconnect work from any task."""

    def __init__(self, registry: ToolRegistry, *, timeout_seconds: float = 30):
        if timeout_seconds <= 0:
            raise ValueError("Expected a positive MCP timeout")
        self.registry = registry
        self.timeout = timedelta(seconds=timeout_seconds)
        self._sessions: dict[str, ClientSession] = {}
        self._connections: dict[str, _Connection] = {}
        self._open = False

    async def __aenter__(self):
        if self._open:
            raise RuntimeError("MCP manager already open")
        self._open = True
        return self

    async def __aexit__(self, *exc):
        self._open = False
        errors: list[BaseException] = []
        for name in list(reversed(self._connections)):
            try:
                await self._close_server(name)
            except BaseException as err:  # noqa: BLE001 -- close every remaining server
                errors.append(err)
        self._sessions.clear()
        if errors:
            raise errors[0]

    def is_connected(self, name: str) -> bool:
        return name in self._sessions

    def connected_servers(self) -> tuple[str, ...]:
        return tuple(self._sessions)

    def server_tools(self, name: str) -> tuple[str, ...]:
        conn = self._connections.get(name)
        return conn.tools if conn is not None else ()

    async def disconnect(self, name: str) -> None:
        if name not in self._connections:
            raise KeyError(name)
        await self._close_server(name)

    async def _close_server(self, name: str) -> None:
        conn = self._connections.pop(name, None)
        self._sessions.pop(name, None)
        if conn is None:
            return
        self._remove_tools(conn.tools)
        conn.stop.set()
        try:
            await conn.task
        except asyncio.CancelledError:
            pass

    async def connect_stdio(
        self,
        name: str,
        *,
        command: str,
        args: Iterable[str] = (),
        env: dict[str, str] | None = None,
        read_only: Iterable[str] = (),
        internal_writes: Iterable[str] = (),
        version: str = "1",
        timeout_seconds: float | None = None,
    ) -> tuple[str, ...]:
        params = StdioServerParameters(command=command, args=list(args), env=env)
        return await self._connect(
            name,
            lambda: stdio_client(params),
            read_only,
            internal_writes,
            version,
            timeout_seconds=timeout_seconds,
        )

    async def connect_http(
        self,
        name: str,
        *,
        url: str,
        headers: dict[str, str] | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        read_only: Iterable[str] = (),
        internal_writes: Iterable[str] = (),
        version: str = "1",
        timeout_seconds: float | None = None,
    ) -> tuple[str, ...]:
        effective = timeout_seconds if timeout_seconds is not None else self.timeout.total_seconds()
        client = httpx.AsyncClient(headers=headers, timeout=effective, transport=transport)
        return await self._connect(
            name,
            lambda: streamable_http_client(url, http_client=client),
            read_only,
            internal_writes,
            version,
            client=client,
            timeout_seconds=timeout_seconds,
        )

    async def _connect(
        self,
        name: str,
        transport_factory,
        read_only: Iterable[str],
        internal_writes: Iterable[str],
        version: str,
        *,
        client: httpx.AsyncClient | None = None,
        timeout_seconds: float | None = None,
    ) -> tuple[str, ...]:
        if not self._open:
            raise RuntimeError("Use async with MCPClientManager(...)")
        if not re.fullmatch(r"[A-Za-z0-9_-]+", name) or name in self._sessions:
            raise ValueError("Invalid or duplicate MCP server name")
        if isinstance(read_only, str):
            raise TypeError("read_only must be a collection of remote tool names")
        if isinstance(internal_writes, str):
            raise TypeError("internal_writes must be a collection of remote tool names")
        if timeout_seconds is not None and timeout_seconds <= 0:
            raise ValueError("Expected a positive MCP timeout")
        trusted_non_writes = set(read_only) | set(internal_writes)
        read_timeout = timedelta(seconds=timeout_seconds) if timeout_seconds else self.timeout

        loop = asyncio.get_running_loop()
        ready: asyncio.Future[tuple[ClientSession, dict[str, Tool]]] = loop.create_future()
        stop = asyncio.Event()

        async def runner():
            try:
                async with AsyncExitStack() as stack:
                    if client is not None:
                        await stack.enter_async_context(client)
                    streams = await stack.enter_async_context(transport_factory())
                    session = await stack.enter_async_context(
                        ClientSession(streams[0], streams[1], read_timeout_seconds=read_timeout)
                    )
                    handshake = await session.initialize()
                    additions: dict[str, Tool] = {}
                    if handshake.capabilities.tools is not None:
                        async for item in _pages(session.list_tools, "tools"):
                            alias = f"{name}__{re.sub(r'[^a-zA-Z0-9_-]', '_', item.name)}"
                            if alias in additions:
                                raise ValueError(f"Duplicate MCP tool alias: {alias}")
                            additions[alias] = _adapter(
                                session,
                                name,
                                item,
                                write=item.name not in trusted_non_writes,
                                version=version,
                            )
                    if not ready.done():
                        ready.set_result((session, additions))
                    await stop.wait()
            except BaseException as exc:  # noqa: BLE001 -- propagate startup error to caller
                if not ready.done():
                    ready.set_exception(exc)

        task = asyncio.create_task(runner(), name=f"forge-mcp-{name}")
        try:
            session, additions = await ready
            self.registry.register_many(additions)
        except BaseException:
            stop.set()
            with suppress(BaseException):
                await task
            raise

        tool_names = tuple(additions)
        self._sessions[name] = session
        self._connections[name] = _Connection(session, tool_names, stop, task)
        return tool_names

    def _remove_tools(self, tool_names: Iterable[str]):
        for name in tool_names:
            if name in self.registry:
                self.registry.unregister(name)

    async def list_resources(self, server: str):
        return [item async for item in _pages(self._sessions[server].list_resources, "resources")]

    async def read_resource(self, server: str, uri: str):
        return await self._sessions[server].read_resource(AnyUrl(uri))

    async def list_prompts(self, server: str):
        return [item async for item in _pages(self._sessions[server].list_prompts, "prompts")]

    async def get_prompt(self, server: str, name: str, arguments: dict[str, str] | None = None):
        return await self._sessions[server].get_prompt(name, arguments)
