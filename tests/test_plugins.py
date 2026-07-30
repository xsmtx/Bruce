from __future__ import annotations

import pytest

from bruce.plugins.manager import PluginManager


@pytest.fixture
async def plugin_manager():
    manager = PluginManager(enabled=["datetime", "system_info", "does_not_exist"])
    await manager.load_enabled()
    return manager


async def test_unknown_plugin_is_skipped_not_fatal(plugin_manager):
    keys = {p["key"] for p in plugin_manager.list_plugins()}
    assert keys == {"datetime", "system_info"}


async def test_tool_specs_include_both_plugins_tools(plugin_manager):
    manager = plugin_manager
    specs = manager.tool_specs()
    names = {s["function"]["name"] for s in specs}
    assert "get_current_datetime" in names
    assert "get_system_status" in names
    for spec in specs:
        assert spec["type"] == "function"
        assert "parameters" in spec["function"]


async def test_call_tool_executes_datetime_plugin(plugin_manager):
    result = await plugin_manager.call_tool("get_current_datetime")
    assert isinstance(result, str) and len(result) > 0


async def test_call_unknown_tool_returns_error_string_not_exception(plugin_manager):
    result = await plugin_manager.call_tool("nonexistent_tool")
    assert "no such tool" in result
