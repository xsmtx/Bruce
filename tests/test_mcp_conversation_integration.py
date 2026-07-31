"""Integration test: a real MCP tool call flowing through the *unmodified*
ConversationManager confirmation-gating dispatch path — proving MCP-sourced
ToolSpecs are indistinguishable from any other plugin's tools to that code
(same mechanism `test_conversation_confirmation.py` already proves for
`delete_file`), not just by code inspection. Uses a real stdio MCP server
(no mocking of the `mcp` SDK).
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from bruce.ai.conversation import ConversationManager
from bruce.ai.providers.base import ToolCallRequest
from bruce.automation.pending_actions import PendingActionManager
from bruce.core.config import MCPServerConfig, PersonalityConfig
from bruce.core.events import EventBus
from bruce.memory.memory_manager import MemoryManager
from bruce.plugins.builtin import mcp_plugin
from bruce.plugins.manager import PluginManager
from bruce.skills.history import ToolCallHistory

_STDIO_SERVER_SCRIPT = '''
from mcp.server.mcpserver import MCPServer

server = MCPServer("calc")


@server.tool()
def multiply(a: int, b: int) -> int:
    """Multiply two numbers."""
    return a * b


if __name__ == "__main__":
    server.run(transport="stdio")
'''


@pytest.fixture
def stdio_server_script(tmp_path: Path) -> Path:
    path = tmp_path / "stdio_server.py"
    path.write_text(_STDIO_SERVER_SCRIPT, encoding="utf-8")
    return path


class _FakeMCPConfig:
    def __init__(self, servers):
        self.servers = servers


class _FakeSettings:
    def __init__(self, sqlite_url, servers):
        self.sqlite_url = sqlite_url
        self.mcp = _FakeMCPConfig(servers)


@pytest.fixture
async def mcp_plugin_manager(stdio_server_script, monkeypatch, tmp_path):
    sqlite_url = f"sqlite:///{(tmp_path / 'mcp_seed.db').as_posix()}"
    settings = _FakeSettings(
        sqlite_url,
        [
            MCPServerConfig(
                name="calc",
                transport="stdio",
                command=sys.executable,
                args=[str(stdio_server_script)],
                default_safety_level="HIGH",
            )
        ],
    )
    monkeypatch.setattr(mcp_plugin, "get_settings", lambda: settings)

    manager = PluginManager(enabled=["mcp"])
    await manager.load_enabled()
    yield manager
    await manager.unload_all()


async def test_mcp_tool_with_high_safety_defers_to_pending_action(
    sqlite_store, fake_vector_store, make_stub_provider, mcp_plugin_manager
):
    bus = EventBus()
    pending = PendingActionManager(sqlite_store, mcp_plugin_manager, bus)
    provider = make_stub_provider(
        reply="Let me calculate that.",
        tool_calls=[
            ToolCallRequest(id="0", name="mcp__calc__multiply", arguments={"a": 6, "b": 7})
        ],
    )
    memory = MemoryManager(sqlite_store, fake_vector_store, provider)
    conversation = ConversationManager(
        provider=provider,
        memory=memory,
        sqlite=sqlite_store,
        personality_config=PersonalityConfig(base_traits=[], language_policy=""),
        plugins=mcp_plugin_manager,
        pending_actions=pending,
        event_bus=bus,
        tool_call_history=ToolCallHistory(sqlite_store),
    )

    chunks = [c async for c in conversation.stream_reply("s1", "multiply 6 and 7")]
    assert "".join(chunks)  # a reply was still produced, per the confirmation-framework contract

    pending_list = pending.list_pending("s1")
    assert len(pending_list) == 1
    assert pending_list[0]["tool_name"] == "mcp__calc__multiply"
    assert pending_list[0]["safety_level"] == "HIGH"

    # Approving it (the only path that ever executes a HIGH-risk tool) runs
    # the real MCP call and returns the real result.
    resolved = await pending.approve(pending_list[0]["id"])
    assert resolved["status"] == "executed"
    assert resolved["result"] == "42"


async def test_mcp_tool_with_read_only_override_executes_immediately(
    sqlite_store, fake_vector_store, make_stub_provider, mcp_plugin_manager
):
    # Same seeded sqlite the fixture connected from — override the trust
    # decision the way PATCH /api/mcp/servers/{name} does, then reconnect
    # so the live tool spec picks up the new safety level.
    import bruce.plugins.builtin.mcp_plugin as mcp_plugin_module
    from bruce.mcp import store as mcp_store
    from bruce.mcp.client_manager import connect_row, get_mcp_client_manager
    from bruce.memory.store import SqliteStore

    settings = mcp_plugin_module.get_settings()
    sqlite = SqliteStore(settings.sqlite_url)
    row = mcp_store.set_safety_level(sqlite, "calc", "READ_ONLY")
    await connect_row(get_mcp_client_manager(), row)

    bus = EventBus()
    pending = PendingActionManager(sqlite_store, mcp_plugin_manager, bus)
    provider = make_stub_provider(
        reply="Let me calculate that.",
        tool_calls=[
            ToolCallRequest(id="0", name="mcp__calc__multiply", arguments={"a": 3, "b": 4})
        ],
    )
    memory = MemoryManager(sqlite_store, fake_vector_store, provider)
    conversation = ConversationManager(
        provider=provider,
        memory=memory,
        sqlite=sqlite_store,
        personality_config=PersonalityConfig(base_traits=[], language_policy=""),
        plugins=mcp_plugin_manager,
        pending_actions=pending,
        event_bus=bus,
        tool_call_history=ToolCallHistory(sqlite_store),
    )

    chunks = [c async for c in conversation.stream_reply("s1", "multiply 3 and 4")]
    assert "".join(chunks)

    # READ_ONLY -> executed immediately, no confirmation needed.
    assert pending.list_pending("s1") == []


async def test_disabling_server_removes_tool_without_restart(mcp_plugin_manager):
    import bruce.plugins.builtin.mcp_plugin as mcp_plugin_module
    from bruce.mcp import store as mcp_store
    from bruce.mcp.client_manager import get_mcp_client_manager
    from bruce.memory.store import SqliteStore

    assert mcp_plugin_manager.find_tool("mcp__calc__multiply") is not None

    settings = mcp_plugin_module.get_settings()
    sqlite = SqliteStore(settings.sqlite_url)
    mcp_store.set_enabled(sqlite, "calc", False)
    await get_mcp_client_manager().disconnect("calc")

    assert mcp_plugin_manager.find_tool("mcp__calc__multiply") is None
