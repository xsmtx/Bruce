"""MCP client support — exposes tools from connected MCP servers as ordinary
`ToolSpec`s, so they flow through the exact same dispatch/confirmation path
as every other plugin's tools. Server connections themselves are managed by
`mcp/client_manager.py`; persistence by `mcp/store.py`. See
docs/ARCHITECTURE.md's "MCP client support" section.
"""

from __future__ import annotations

import asyncio
from typing import Any

from bruce.automation.safety import SafetyLevel
from bruce.core.config import get_settings
from bruce.core.logging import get_logger
from bruce.mcp import store
from bruce.mcp.client_manager import connect_row, get_mcp_client_manager
from bruce.memory.store import SqliteStore
from bruce.plugins.base import Plugin, ToolSpec

logger = get_logger(__name__)

_MAX_TOOL_NAME_LENGTH = 64  # common OpenAI/Ollama function-name cap


def _tool_name(server_name: str, tool_name: str) -> str:
    composed = f"mcp__{server_name}__{tool_name}"
    if len(composed) > _MAX_TOOL_NAME_LENGTH:
        truncated = composed[:_MAX_TOOL_NAME_LENGTH]
        logger.warning(
            "mcp_tool_name_truncated", server=server_name, tool=tool_name, truncated=truncated
        )
        return truncated
    return composed


class MCPPlugin(Plugin):
    name = "mcp"
    description = "Tools exposed by connected MCP (Model Context Protocol) servers."

    async def on_load(self) -> None:
        # Throwaway SqliteStore — a second SQLAlchemy engine against the
        # same bruce.db file the app's long-lived container.sqlite already
        # holds open. Safe: SQLite tolerates multiple engines against one
        # file, and mcp_servers writes are rare (seed-once + occasional API
        # mutation). No DI path exists into a zero-arg-constructed Plugin,
        # so this mirrors search_plugin.py's "construct fresh, don't hold a
        # handle" precedent rather than sharing the container's instance.
        sqlite = SqliteStore(get_settings().sqlite_url)
        store.seed_from_config(sqlite, get_settings().mcp.servers)
        rows = [row for row in store.list_servers(sqlite) if row.enabled]
        manager = get_mcp_client_manager()
        await asyncio.gather(*(connect_row(manager, row) for row in rows))

    async def on_unload(self) -> None:
        await get_mcp_client_manager().disconnect_all()

    def tools(self) -> list[ToolSpec]:
        specs: list[ToolSpec] = []
        for server_name, safety_level, tool in get_mcp_client_manager().list_all_tools():
            try:
                specs.append(self._build_tool_spec(server_name, safety_level, tool))
            except Exception:
                logger.exception("mcp_tool_spec_build_failed", server=server_name, tool=tool.name)
        return specs

    def _build_tool_spec(self, server_name: str, safety_level: SafetyLevel, tool: Any) -> ToolSpec:
        name = _tool_name(server_name, tool.name)
        tool_name = tool.name

        async def handler(**kwargs: Any) -> str:
            return await get_mcp_client_manager().call_tool(server_name, tool_name, kwargs)

        return ToolSpec(
            name,
            tool.description or f"MCP tool '{tool_name}' from server '{server_name}'.",
            tool.input_schema,
            handler,
            safety_level=safety_level,
        )
