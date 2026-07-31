"""Discovers, loads, and exposes built-in plugins.

Phase 1 discovery is a static registry of built-ins gated by config; a
`plugins/installed/` drop-in directory for third-party plugins is a natural
Phase-2 extension of `_BUILTIN_REGISTRY` below, not a redesign.
"""

from __future__ import annotations

import importlib

from bruce.core.logging import get_logger
from bruce.plugins.base import Plugin, ToolSpec

logger = get_logger(__name__)

# (module path, class name) rather than an imported class -- resolved lazily
# in load_enabled(), only for keys actually requested. Some builtins (e.g.
# desktop_plugin) import Windows-only packages at their own module top level;
# importing them eagerly here regardless of `enabled` would break on any
# platform lacking those packages, even for plugins that don't use them.
_BUILTIN_REGISTRY: dict[str, tuple[str, str]] = {
    "datetime": ("bruce.plugins.builtin.datetime_plugin", "DateTimePlugin"),
    "system_info": ("bruce.plugins.builtin.system_info_plugin", "SystemInfoPlugin"),
    "file_ops": ("bruce.plugins.builtin.file_ops_plugin", "FileOpsPlugin"),
    "terminal": ("bruce.plugins.builtin.terminal_plugin", "TerminalPlugin"),
    "desktop": ("bruce.plugins.builtin.desktop_plugin", "DesktopPlugin"),
    "screen": ("bruce.plugins.builtin.screen_plugin", "ScreenPlugin"),
    "repo": ("bruce.plugins.builtin.repo_plugin", "RepoPlugin"),
    "search": ("bruce.plugins.builtin.search_plugin", "SearchPlugin"),
    "mcp": ("bruce.plugins.builtin.mcp_plugin", "MCPPlugin"),
    "web": ("bruce.plugins.builtin.web_plugin", "WebPlugin"),
    "news": ("bruce.plugins.builtin.news_plugin", "NewsPlugin"),
}


class PluginManager:
    def __init__(self, enabled: list[str]) -> None:
        self._plugins: dict[str, Plugin] = {}
        self._requested = enabled

    async def load_enabled(self) -> None:
        for key in self._requested:
            entry = _BUILTIN_REGISTRY.get(key)
            if entry is None:
                logger.warning("unknown_plugin_requested", plugin=key)
                continue
            module_path, class_name = entry
            try:
                module = importlib.import_module(module_path)
                plugin_cls: type[Plugin] = getattr(module, class_name)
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
