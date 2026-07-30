"""Plugin-level tests stub `get_mcp_client_manager()` entirely — same
convention as `test_search_plugin.py` faking its stores — so this layer
doesn't need a real MCP connection."""

from __future__ import annotations

from bruce.automation.safety import SafetyLevel
from bruce.core.config import MCPServerConfig
from bruce.plugins.builtin import mcp_plugin
from bruce.plugins.builtin.mcp_plugin import MCPPlugin, _tool_name


class _FakeTool:
    def __init__(self, name, description=None, input_schema=None):
        self.name = name
        self.description = description
        self.input_schema = input_schema or {"type": "object", "properties": {}}


class _BrokenTool:
    """Missing input_schema -> AttributeError when a ToolSpec is built from it."""

    def __init__(self, name):
        self.name = name
        self.description = "broken"


class _FakeManager:
    def __init__(self, tools):
        self._tools = tools  # list[(server_name, safety_level, tool)]

    def list_all_tools(self):
        return self._tools


class _FakeMCPConfig:
    def __init__(self, servers):
        self.servers = servers


class _FakeSettings:
    def __init__(self, sqlite_url, servers):
        self.sqlite_url = sqlite_url
        self.mcp = _FakeMCPConfig(servers)


def test_tool_name_basic_composition():
    assert _tool_name("myserver", "mytool") == "mcp__myserver__mytool"


def test_tool_name_truncated_when_composite_too_long():
    long_name = "x" * 100
    result = _tool_name(long_name, "tool")
    assert len(result) <= 64


def test_tools_uses_safety_level_from_manager(monkeypatch):
    fake = _FakeManager(
        [
            ("trusted-srv", SafetyLevel.READ_ONLY, _FakeTool("search")),
            ("untrusted-srv", SafetyLevel.HIGH, _FakeTool("delete")),
        ]
    )
    monkeypatch.setattr(mcp_plugin, "get_mcp_client_manager", lambda: fake)

    specs = MCPPlugin().tools()

    by_name = {s.name: s for s in specs}
    assert by_name["mcp__trusted-srv__search"].safety_level == SafetyLevel.READ_ONLY
    assert by_name["mcp__untrusted-srv__delete"].safety_level == SafetyLevel.HIGH


def test_tool_parameters_pass_through_input_schema_unmodified(monkeypatch):
    schema = {"type": "object", "properties": {"q": {"type": "string"}}, "required": ["q"]}
    fake = _FakeManager([("srv", SafetyLevel.HIGH, _FakeTool("search", input_schema=schema))])
    monkeypatch.setattr(mcp_plugin, "get_mcp_client_manager", lambda: fake)

    specs = MCPPlugin().tools()

    assert specs[0].parameters == schema


async def test_tool_handler_dispatches_to_manager_call_tool(monkeypatch):
    calls = []

    class _CallableFakeManager(_FakeManager):
        async def call_tool(self, server_name, tool_name, arguments):
            calls.append((server_name, tool_name, arguments))
            return "the result"

    fake = _CallableFakeManager([("srv", SafetyLevel.HIGH, _FakeTool("search"))])
    monkeypatch.setattr(mcp_plugin, "get_mcp_client_manager", lambda: fake)

    spec = MCPPlugin().tools()[0]
    result = await spec.handler(query="hello")

    assert result == "the result"
    assert calls == [("srv", "search", {"query": "hello"})]


def test_malformed_tool_on_one_server_does_not_blank_other_servers(monkeypatch):
    fake = _FakeManager(
        [
            ("bad-srv", SafetyLevel.HIGH, _BrokenTool("broken")),
            ("good-srv", SafetyLevel.HIGH, _FakeTool("fine")),
        ]
    )
    monkeypatch.setattr(mcp_plugin, "get_mcp_client_manager", lambda: fake)

    specs = MCPPlugin().tools()

    assert len(specs) == 1
    assert specs[0].name == "mcp__good-srv__fine"


def test_no_connected_servers_yields_no_tools(monkeypatch):
    monkeypatch.setattr(mcp_plugin, "get_mcp_client_manager", lambda: _FakeManager([]))

    assert MCPPlugin().tools() == []


async def test_on_load_seeds_and_connects_enabled_servers(tmp_path, monkeypatch):
    db_path = tmp_path / "test.db"
    settings = _FakeSettings(
        f"sqlite:///{db_path.as_posix()}",
        [
            MCPServerConfig(
                name="srv1", transport="http", url="http://x", default_safety_level="LOW"
            )
        ],
    )
    monkeypatch.setattr(mcp_plugin, "get_settings", lambda: settings)

    connected = []

    async def fake_connect_row(manager, row):
        connected.append(row.name)
        return True

    monkeypatch.setattr(mcp_plugin, "connect_row", fake_connect_row)

    await MCPPlugin().on_load()

    assert connected == ["srv1"]


async def test_on_load_skips_disabled_servers(tmp_path, monkeypatch):
    from bruce.mcp import store
    from bruce.memory.store import SqliteStore

    db_path = tmp_path / "test.db"
    sqlite_url = f"sqlite:///{db_path.as_posix()}"
    sqlite = SqliteStore(sqlite_url)
    store.add_server(sqlite, name="disabled-srv", transport="http", url="http://x", enabled=False)

    settings = _FakeSettings(sqlite_url, [])
    monkeypatch.setattr(mcp_plugin, "get_settings", lambda: settings)

    connected = []

    async def fake_connect_row(manager, row):
        connected.append(row.name)
        return True

    monkeypatch.setattr(mcp_plugin, "connect_row", fake_connect_row)

    await MCPPlugin().on_load()

    assert connected == []


async def test_on_unload_disconnects_all(monkeypatch):
    called = []

    class _FakeManager2:
        async def disconnect_all(self):
            called.append(True)

    monkeypatch.setattr(mcp_plugin, "get_mcp_client_manager", lambda: _FakeManager2())

    await MCPPlugin().on_unload()

    assert called == [True]
