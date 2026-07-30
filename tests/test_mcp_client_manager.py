"""MCPClientManager tests against real transports (no mocking of the `mcp`
SDK): a real stdio subprocess (a tiny fixture server script written to
tmp_path and launched with `sys.executable`) and a real remote/HTTP
transport (an `MCPServer.streamable_http_app()` served by `uvicorn` on
`127.0.0.1` with an OS-assigned port, in a background task) — both
verified live during design against Windows subprocess/anyio task-affinity
quirks in this exact SDK version.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest
import uvicorn
from mcp.server.mcpserver import MCPServer

from bruce.automation.safety import SafetyLevel
from bruce.mcp.client_manager import MCPClientManager

_STDIO_SERVER_SCRIPT = '''
from mcp.server.mcpserver import MCPServer

server = MCPServer("stdio-test-server")


@server.tool()
def multiply(a: int, b: int) -> int:
    """Multiply two numbers."""
    return a * b


if __name__ == "__main__":
    server.run(transport="stdio")
'''

_SLEEPING_STDIO_SCRIPT = """
import time
time.sleep(60)
"""


@pytest.fixture
def stdio_server_script(tmp_path: Path) -> Path:
    path = tmp_path / "stdio_server.py"
    path.write_text(_STDIO_SERVER_SCRIPT, encoding="utf-8")
    return path


@pytest.fixture
def sleeping_script(tmp_path: Path) -> Path:
    path = tmp_path / "sleeping.py"
    path.write_text(_SLEEPING_STDIO_SCRIPT, encoding="utf-8")
    return path


@pytest.fixture
def manager():
    return MCPClientManager()


async def test_stdio_connect_list_and_call_tool(manager, stdio_server_script):
    ok = await manager.connect(
        "stdio-srv",
        transport="stdio",
        command=sys.executable,
        args=[str(stdio_server_script)],
        default_safety_level=SafetyLevel.HIGH,
    )
    assert ok is True
    assert manager.is_connected("stdio-srv") is True

    tools = manager.list_all_tools()
    assert [(name, level, tool.name) for name, level, tool in tools] == [
        ("stdio-srv", SafetyLevel.HIGH, "multiply")
    ]

    result = await manager.call_tool("stdio-srv", "multiply", {"a": 6, "b": 7})
    assert result == "42"

    await manager.disconnect("stdio-srv")
    assert manager.is_connected("stdio-srv") is False


async def test_bad_stdio_command_fails_gracefully_without_affecting_others(
    manager, stdio_server_script
):
    ok_good = await manager.connect(
        "good-srv", transport="stdio", command=sys.executable, args=[str(stdio_server_script)]
    )
    assert ok_good is True

    ok_bad = await manager.connect("bad-srv", transport="stdio", command="no-such-command-xyz")
    assert ok_bad is False
    assert manager.is_connected("bad-srv") is False
    assert manager.is_connected("good-srv") is True  # unaffected

    await manager.disconnect("good-srv")


async def test_hung_connect_is_bounded_by_timeout(manager, sleeping_script, monkeypatch):
    import bruce.mcp.client_manager as client_manager_module

    monkeypatch.setattr(client_manager_module, "_CONNECT_TIMEOUT_SECONDS", 1.0)

    ok = await manager.connect(
        "hung-srv", transport="stdio", command=sys.executable, args=[str(sleeping_script)]
    )
    assert ok is False
    assert manager.is_connected("hung-srv") is False


async def test_call_tool_on_unconnected_server_returns_error_not_raise(manager):
    result = await manager.call_tool("nope", "whatever", {})
    assert "Error" in result
    assert "not connected" in result


async def test_call_unknown_tool_returns_error_not_raise(manager, stdio_server_script):
    await manager.connect(
        "srv", transport="stdio", command=sys.executable, args=[str(stdio_server_script)]
    )
    result = await manager.call_tool("srv", "does_not_exist", {})
    assert "Error" in result
    await manager.disconnect("srv")


async def test_disconnect_and_disconnect_all_are_idempotent(manager, stdio_server_script):
    await manager.disconnect("never-connected")  # no-op, must not raise

    await manager.connect(
        "srv", transport="stdio", command=sys.executable, args=[str(stdio_server_script)]
    )
    await manager.disconnect("srv")
    await manager.disconnect("srv")  # idempotent

    await manager.disconnect_all()  # nothing connected — must not raise


async def test_reconnect_same_name_replaces_old_connection(manager, stdio_server_script):
    for _ in range(2):
        ok = await manager.connect(
            "srv", transport="stdio", command=sys.executable, args=[str(stdio_server_script)]
        )
        assert ok is True

    assert len(manager.list_all_tools()) == 1  # not duplicated
    await manager.disconnect("srv")


async def test_remote_http_transport_connect_and_call_tool(manager):
    server = MCPServer("http-test-server")

    @server.tool()
    def echo(text: str) -> str:
        """Echo text back."""
        return text

    app = server.streamable_http_app(streamable_http_path="/mcp")
    config = uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning")
    uv_server = uvicorn.Server(config)
    task = asyncio.create_task(uv_server.serve())
    while not uv_server.started:
        await asyncio.sleep(0.02)
    port = uv_server.servers[0].sockets[0].getsockname()[1]

    try:
        ok = await manager.connect(
            "http-srv",
            transport="http",
            url=f"http://127.0.0.1:{port}/mcp",
            default_safety_level=SafetyLevel.READ_ONLY,
        )
        assert ok is True

        result = await manager.call_tool("http-srv", "echo", {"text": "hello remote"})
        assert result == "hello remote"

        tools = manager.list_all_tools()
        assert tools == [("http-srv", SafetyLevel.READ_ONLY, tools[0][2])]

        await manager.disconnect("http-srv")
    finally:
        uv_server.should_exit = True
        await task


async def test_http_transport_requires_url():
    manager = MCPClientManager()
    ok = await manager.connect("srv", transport="http")
    assert ok is False


async def test_stdio_transport_requires_command():
    manager = MCPClientManager()
    ok = await manager.connect("srv", transport="stdio")
    assert ok is False


async def test_unknown_transport_fails_gracefully():
    manager = MCPClientManager()
    ok = await manager.connect("srv", transport="carrier-pigeon")
    assert ok is False


async def test_disconnect_all_via_gather_does_not_raise_task_affinity_error(
    manager, stdio_server_script
):
    """Regression test: connecting N servers concurrently (asyncio.gather in
    MCPPlugin.on_load) and later disconnecting them concurrently
    (asyncio.gather in disconnect_all) must not hit anyio's "cancel scope
    entered/exited in different task" error — the whole reason each
    connection owns a dedicated background task internally."""
    await asyncio.gather(
        *(
            manager.connect(
                f"srv-{i}",
                transport="stdio",
                command=sys.executable,
                args=[str(stdio_server_script)],
            )
            for i in range(3)
        )
    )
    assert len(manager.list_all_tools()) == 3

    await manager.disconnect_all()
    assert manager.list_all_tools() == []
