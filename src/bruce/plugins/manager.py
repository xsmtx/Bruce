"""Discovers, loads, and exposes built-in plugins.

Phase 1 discovery is a static registry of built-ins gated by config; a
`plugins/installed/` drop-in directory for third-party plugins is a natural
Phase-2 extension of `_BUILTIN_REGISTRY` below, not a redesign.
"""

from __future__ import annotations

from bruce.core.logging import get_logger
from bruce.plugins.base import Plugin, ToolSpec
from bruce.plugins.builtin.datetime_plugin import DateTimePlugin
from bruce.plugins.builtin.desktop_plugin import DesktopPlugin
from bruce.plugins.builtin.file_ops_plugin import FileOpsPlugin
from bruce.plugins.builtin.mcp_plugin import MCPPlugin
from bruce.plugins.builtin.news_plugin import NewsPlugin
from bruce.plugins.builtin.repo_plugin import RepoPlugin
from bruce.plugins.builtin.screen_plugin import ScreenPlugin
from bruce.plugins.builtin.search_plugin import SearchPlugin
from bruce.plugins.builtin.system_info_plugin import SystemInfoPlugin
from bruce.plugins.builtin.terminal_plugin import TerminalPlugin
from bruce.plugins.builtin.web_plugin import WebPlugin

logger = get_logger(__name__)

_BUILTIN_REGISTRY: dict[str, type[Plugin]] = {
    "datetime": DateTimePlugin,
    "system_info": SystemInfoPlugin,
    "file_ops": FileOpsPlugin,
    "terminal": TerminalPlugin,
    "desktop": DesktopPlugin,
    "screen": ScreenPlugin,
    "repo": RepoPlugin,
    "search": SearchPlugin,
    "mcp": MCPPlugin,
    "web": WebPlugin,
    "news": NewsPlugin,
}


class PluginManager:
    def __init__(self, enabled: list[str]) -> None:
        self._plugins: dict[str, Plugin] = {}
        self._requested = enabled

    async def load_enabled(self) -> None:
        for key in self._requested:
            plugin_cls = _BUILTIN_REGISTRY.get(key)
            if plugin_cls is None:
                logger.warning("unknown_plugin_requested", plugin=key)
                continue
            try:
                plugin = plugin_cls()
                await plugin.on_load()
                self._plugins[key] = plugin
                logger.info("plugin_loaded", plugin=key)
            except Exception:
                logger.exception("plugin_load_failed", plugin=key)

    async def unload_all(self) -> None:
        for key, plugin in self._plugins.items():
            try:
                await plugin.on_unload()
            except Exception:
                logger.exception("plugin_unload_failed", plugin=key)

    def tool_specs(self) -> list[dict[str, object]]:
        specs: list[dict[str, object]] = []
        for plugin in self._plugins.values():
            try:
                specs.extend(tool.as_llm_tool() for tool in plugin.tools())
            except Exception:
                logger.exception("plugin_tools_failed", plugin=plugin.name)
        return specs

    def find_tool(self, tool_name: str) -> ToolSpec | None:
        for plugin in self._plugins.values():
            try:
                for tool in plugin.tools():
                    if tool.name == tool_name:
                        return tool
            except Exception:
                logger.exception("plugin_tools_failed", plugin=plugin.name)
        return None

    async def call_tool(self, tool_name: str, **kwargs: object) -> str:
        tool = self.find_tool(tool_name)
        if tool is None:
            return f"Error: no such tool '{tool_name}'"
        try:
            return await tool.handler(**kwargs)
        except Exception as exc:
            logger.exception("plugin_tool_call_failed", tool=tool_name)
            return f"Error: tool '{tool_name}' failed: {exc}"

    def list_plugins(self) -> list[dict[str, str]]:
        return [
            {"key": key, "name": p.name, "description": p.description}
            for key, p in self._plugins.items()
        ]
