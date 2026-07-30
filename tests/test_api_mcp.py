"""API-route tests for dynamic MCP server management. Uses a real stdio
subprocess (a tiny fixture script written to tmp_path) so "connected: true"
in responses reflects a genuine live connection, not a stub — the actual
"dynamic, no restart" behavior this endpoint exists for.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from bruce.core.config import get_settings
from tests.conftest import FakeVectorStore, StubProvider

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


@pytest.fixture
def stdio_server_script(tmp_path: Path) -> Path:
    path = tmp_path / "stdio_server.py"
    path.write_text(_STDIO_SERVER_SCRIPT, encoding="utf-8")
    return path


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("BRUCE_MEMORY__SQLITE_PATH", str(tmp_path / "test.db"))
    monkeypatch.setenv("BRUCE_MEMORY__CHROMA_PATH", str(tmp_path / "chroma"))
    get_settings.cache_clear()

    import bruce.main as main_module

    monkeypatch.setattr(main_module, "build_provider", lambda config: StubProvider(reply="Hello!"))
    monkeypatch.setattr(main_module, "VectorStore", FakeVectorStore)

    app = main_module.create_app()
    with TestClient(app) as test_client:
        yield test_client

    get_settings.cache_clear()


def _server_body(name: str, script: Path, **overrides) -> dict:
    body = {
        "name": name,
        "transport": "stdio",
        "command": sys.executable,
        "args": [str(script)],
        "default_safety_level": "HIGH",
    }
    body.update(overrides)
    return body


def test_list_starts_empty(client):
    resp = client.get("/api/mcp/servers")
    assert resp.status_code == 200
    assert resp.json() == []


def test_add_server_connects_live_and_persists(client, stdio_server_script):
    resp = client.post("/api/mcp/servers", json=_server_body("srv1", stdio_server_script))
    assert resp.status_code == 201
    body = resp.json()
    assert body["name"] == "srv1"
    assert body["connected"] is True
    assert body["enabled"] is True

    listed = client.get("/api/mcp/servers").json()
    assert len(listed) == 1
    assert listed[0]["connected"] is True


def test_add_duplicate_name_returns_409(client, stdio_server_script):
    client.post("/api/mcp/servers", json=_server_body("srv1", stdio_server_script))
    resp = client.post("/api/mcp/servers", json=_server_body("srv1", stdio_server_script))
    assert resp.status_code == 409


def test_add_invalid_transport_returns_400(client):
    resp = client.post("/api/mcp/servers", json={"name": "bad", "transport": "carrier-pigeon"})
    assert resp.status_code == 400


def test_add_stdio_without_command_returns_400(client):
    resp = client.post("/api/mcp/servers", json={"name": "bad", "transport": "stdio"})
    assert resp.status_code == 400


def test_add_http_without_url_returns_400(client):
    resp = client.post("/api/mcp/servers", json={"name": "bad", "transport": "http"})
    assert resp.status_code == 400


def test_add_disabled_server_does_not_connect(client, stdio_server_script):
    resp = client.post(
        "/api/mcp/servers", json=_server_body("srv1", stdio_server_script, enabled=False)
    )
    assert resp.status_code == 201
    assert resp.json()["connected"] is False
    assert resp.json()["enabled"] is False


def test_disable_then_enable_round_trips_live_connection(client, stdio_server_script):
    client.post("/api/mcp/servers", json=_server_body("srv1", stdio_server_script))

    resp = client.post("/api/mcp/servers/srv1/disable")
    assert resp.status_code == 200
    assert resp.json()["enabled"] is False
    assert resp.json()["connected"] is False

    resp = client.post("/api/mcp/servers/srv1/enable")
    assert resp.status_code == 200
    assert resp.json()["enabled"] is True
    assert resp.json()["connected"] is True


def test_patch_safety_level_takes_effect_immediately(client, stdio_server_script):
    client.post("/api/mcp/servers", json=_server_body("srv1", stdio_server_script))

    resp = client.patch("/api/mcp/servers/srv1", json={"default_safety_level": "READ_ONLY"})
    assert resp.status_code == 200
    assert resp.json()["default_safety_level"] == "READ_ONLY"
    assert resp.json()["connected"] is True  # reconnected, not just left dangling


def test_patch_invalid_safety_level_returns_400(client, stdio_server_script):
    client.post("/api/mcp/servers", json=_server_body("srv1", stdio_server_script))
    resp = client.patch("/api/mcp/servers/srv1", json={"default_safety_level": "NOPE"})
    assert resp.status_code == 400


def test_delete_server_disconnects_and_removes(client, stdio_server_script):
    client.post("/api/mcp/servers", json=_server_body("srv1", stdio_server_script))

    resp = client.delete("/api/mcp/servers/srv1")
    assert resp.status_code == 204

    assert client.get("/api/mcp/servers").json() == []


def test_enable_unknown_server_returns_404(client):
    assert client.post("/api/mcp/servers/nope/enable").status_code == 404


def test_disable_unknown_server_returns_404(client):
    assert client.post("/api/mcp/servers/nope/disable").status_code == 404


def test_patch_unknown_server_returns_404(client):
    resp = client.patch("/api/mcp/servers/nope", json={"default_safety_level": "HIGH"})
    assert resp.status_code == 404


def test_delete_unknown_server_returns_404(client):
    assert client.delete("/api/mcp/servers/nope").status_code == 404
