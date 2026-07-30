"""Live MCP server connections.

Module-level singleton (mirrors `core/events.py`'s `_bus`/`get_event_bus()`)
— the only DI path available, since `MCPPlugin` is zero-arg constructed by
`PluginManager.load_enabled()` and there's no way to inject a per-instance
dependency into a `Plugin` today. Deliberately holds no DB/config
knowledge — callers (the plugin's `on_load()`, the API routes) look up
`McpServer` rows themselves and hand this manager only what it needs to
connect; persistence lives in `mcp/store.py`.

**Task-affinity, found live, not assumed**: the `mcp` SDK's transports use
`anyio` task groups/cancel scopes internally, which are bound to whichever
asyncio Task entered them — a connection's `__aenter__`, every `call_tool`,
and its `__aexit__` must all run on the *same* Task for its entire life, or
anyio raises "Attempted to exit cancel scope in a different task than it
was entered in" (confirmed by reproducing it with both `asyncio.wait_for`
and `asyncio.gather`, which both spawn wrapper Tasks). Since this manager's
whole point is that `connect()` (e.g. from `MCPPlugin.on_load()`) and later
`call_tool()`/`disconnect()` (e.g. from an unrelated FastAPI request task)
are called from different tasks, each connection gets its own dedicated
background task (`_ServerConnection._run`) that owns the `mcp.Client` for
its entire lifetime; every other task talks to it through a queue instead
of touching the client directly.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
from collections import defaultdict
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from bruce.mcp.models import McpServer

import mcp
import mcp.types as types
from mcp.client.stdio import StdioServerParameters, stdio_client

from bruce.automation.safety import SafetyLevel
from bruce.core.logging import get_logger

logger = get_logger(__name__)

_CONNECT_TIMEOUT_SECONDS = 15.0
_CALL_TIMEOUT_SECONDS = 60.0


def _build_server(
    transport: str,
    command: str | None,
    args: list[str] | None,
    env: dict[str, str] | None,
    url: str | None,
):
    if transport == "stdio":
        if not command:
            raise ValueError("stdio transport requires 'command'")
        params = StdioServerParameters(command=command, args=list(args or []), env=env)
        return stdio_client(params)
    if transport == "http":
        if not url:
            raise ValueError("http transport requires 'url'")
        return url
    raise ValueError(f"unknown MCP transport: {transport!r}")


def _format_content(content: list) -> str:
    parts = []
    for block in content:
        if isinstance(block, types.TextContent):
            parts.append(block.text)
        elif isinstance(block, types.ImageContent):
            parts.append("[image content omitted]")
        elif isinstance(block, types.EmbeddedResource):
            uri = getattr(getattr(block, "resource", None), "uri", "?")
            parts.append(f"[embedded resource: {uri}]")
        else:
            parts.append(f"[unsupported content type: {type(block).__name__}]")
    return "\n".join(parts)


@dataclass
class _Call:
    tool_name: str
    arguments: dict
    future: asyncio.Future


class _ServerConnection:
    """Owns one `mcp.Client` for its entire life on a single dedicated task."""

    def __init__(self, name: str, server_factory, default_safety_level: SafetyLevel) -> None:
        self.name = name
        self.default_safety_level = default_safety_level
        self.tools: list[types.Tool] = []
        self._server_factory = server_factory
        self._queue: asyncio.Queue[_Call | None] = asyncio.Queue()
        self._ready: asyncio.Future[bool] = asyncio.get_event_loop().create_future()
        self._task = asyncio.create_task(self._run())

    async def _run(self) -> None:
        try:
            server = self._server_factory()
            async with mcp.Client(server, read_timeout_seconds=_CALL_TIMEOUT_SECONDS) as client:
                tools_result = await client.list_tools()
                self.tools = list(tools_result.tools)
                if not self._ready.done():
                    self._ready.set_result(True)
                while True:
                    call = await self._queue.get()
                    if call is None:
                        break
                    try:
                        result = await client.call_tool(call.tool_name, call.arguments)
                        if not call.future.done():
                            call.future.set_result(result)
                    except Exception as exc:
                        if not call.future.done():
                            call.future.set_exception(exc)
        except asyncio.CancelledError:
            if not self._ready.done():
                self._ready.set_exception(RuntimeError("connect cancelled"))
            raise
        except Exception as exc:
            if not self._ready.done():
                self._ready.set_exception(exc)
            else:
                logger.exception("mcp_server_connection_failed", server=self.name)

    async def wait_ready(self, timeout: float) -> None:
        try:
            async with asyncio.timeout(timeout):
                await self._ready
        except TimeoutError:
            # The handshake never reached the request loop — cancelling is
            # the only way to unwind it, and it's safe here because the
            # cancellation is delivered to the task that actually owns the
            # anyio cancel scope (itself), unlike wrapping the caller in
            # wait_for/gather.
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            raise

    async def call_tool(self, tool_name: str, arguments: dict) -> types.CallToolResult:
        future: asyncio.Future = asyncio.get_event_loop().create_future()
        await self._queue.put(_Call(tool_name, arguments, future))
        return await future

    async def close(self) -> None:
        if self._task.done():
            return
        await self._queue.put(None)
        with contextlib.suppress(Exception):
            await self._task


class MCPClientManager:
    def __init__(self) -> None:
        self._connected: dict[str, _ServerConnection] = {}
        self._locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

    async def connect(
        self,
        name: str,
        *,
        transport: str,
        command: str | None = None,
        args: list[str] | None = None,
        env: dict[str, str] | None = None,
        url: str | None = None,
        default_safety_level: SafetyLevel = SafetyLevel.HIGH,
    ) -> bool:
        """Connects (or reconnects) `name`. Never raises — logs and returns
        False on any failure, including a hung handshake past the connect
        timeout, so one bad server can't block startup or take others down."""
        async with self._locks[name]:
            if name in self._connected:
                await self._disconnect_locked(name)

            def factory(t=transport, c=command, a=args, e=env, u=url):
                return _build_server(t, c, a, e, u)

            connection = _ServerConnection(name, factory, default_safety_level)
            try:
                await connection.wait_ready(_CONNECT_TIMEOUT_SECONDS)
            except Exception:
                logger.exception("mcp_server_connect_failed", server=name)
                return False

            self._connected[name] = connection
            logger.info("mcp_server_connected", server=name, tool_count=len(connection.tools))
            return True

    async def disconnect(self, name: str) -> None:
        async with self._locks[name]:
            await self._disconnect_locked(name)

    async def _disconnect_locked(self, name: str) -> None:
        connection = self._connected.pop(name, None)
        if connection is None:
            return
        try:
            await connection.close()
        except Exception:
            logger.exception("mcp_server_disconnect_failed", server=name)
        logger.info("mcp_server_disconnected", server=name)

    async def disconnect_all(self) -> None:
        await asyncio.gather(*(self.disconnect(name) for name in list(self._connected)))

    def is_connected(self, name: str) -> bool:
        return name in self._connected

    def list_all_tools(self) -> list[tuple[str, SafetyLevel, types.Tool]]:
        return [
            (name, connection.default_safety_level, tool)
            for name, connection in self._connected.items()
            for tool in connection.tools
        ]

    async def call_tool(self, server_name: str, tool_name: str, arguments: dict) -> str:
        connection = self._connected.get(server_name)
        if connection is None:
            return f"Error: MCP server '{server_name}' is not connected"
        try:
            result = await connection.call_tool(tool_name, arguments)
        except Exception as exc:
            logger.exception("mcp_tool_call_failed", server=server_name, tool=tool_name)
            return f"Error: MCP tool call failed: {exc}"
        text = _format_content(result.content)
        return f"Error: {text}" if result.is_error else text


_manager = MCPClientManager()


def get_mcp_client_manager() -> MCPClientManager:
    return _manager


async def connect_row(manager: MCPClientManager, row: McpServer) -> bool:
    """Shared `McpServer` row -> `connect()` call, used by both
    `MCPPlugin.on_load()` and `api/routes/mcp.py` so the row-to-params
    mapping (JSON-decoding `args`/`env`, resolving `default_safety_level`)
    lives in exactly one place."""
    args = json.loads(row.args_json) if row.args_json else []
    env = json.loads(row.env_json) if row.env_json else None
    return await manager.connect(
        row.name,
        transport=row.transport,
        command=row.command,
        args=args,
        env=env,
        url=row.url,
        default_safety_level=SafetyLevel[row.default_safety_level],
    )
