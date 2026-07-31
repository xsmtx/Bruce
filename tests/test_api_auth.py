"""api/security.py's require_token + the WS token guards: no token configured
must behave exactly as before (backward compatible for the loopback-only dev
workflow); a configured token must actually gate both HTTP and WebSocket
routes; a non-loopback host with no token must refuse to start."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from bruce.core.config import get_settings
from tests.conftest import FakeVectorStore, StubProvider


def _build_app(monkeypatch, tmp_path):
    monkeypatch.setenv("BRUCE_MEMORY__SQLITE_PATH", str(tmp_path / "test.db"))
    monkeypatch.setenv("BRUCE_MEMORY__CHROMA_PATH", str(tmp_path / "chroma"))
    get_settings.cache_clear()

    import bruce.main as main_module

    monkeypatch.setattr(main_module, "build_provider", lambda config: StubProvider(reply="Hello!"))
    monkeypatch.setattr(main_module, "VectorStore", FakeVectorStore)
    return main_module.create_app()


@pytest.fixture
def client_no_token(tmp_path, monkeypatch):
    app = _build_app(monkeypatch, tmp_path)
    with TestClient(app) as test_client:
        yield test_client
    get_settings.cache_clear()


@pytest.fixture
def client_with_token(tmp_path, monkeypatch):
    monkeypatch.setenv("BRUCE_SERVER__API_TOKEN", "secret-token")
    app = _build_app(monkeypatch, tmp_path)
    with TestClient(app) as test_client:
        yield test_client
    get_settings.cache_clear()


def test_no_token_configured_allows_open_access(client_no_token):
    resp = client_no_token.get("/api/skills")
    assert resp.status_code == 200


def test_token_configured_rejects_missing_header(client_with_token):
    resp = client_with_token.get("/api/skills")
    assert resp.status_code == 401


def test_token_configured_rejects_wrong_token(client_with_token):
    resp = client_with_token.get("/api/skills", headers={"Authorization": "Bearer wrong"})
    assert resp.status_code == 401


def test_token_configured_accepts_correct_token(client_with_token):
    resp = client_with_token.get("/api/skills", headers={"Authorization": "Bearer secret-token"})
    assert resp.status_code == 200


def test_ws_no_token_configured_connects_normally(client_no_token):
    with client_no_token.websocket_connect("/api/ws/voice-events"):
        pass


def test_ws_token_configured_rejects_missing_token(client_with_token):
    with pytest.raises(WebSocketDisconnect):
        with client_with_token.websocket_connect("/api/ws/voice-events"):
            pass


def test_ws_token_configured_rejects_wrong_token(client_with_token):
    with pytest.raises(WebSocketDisconnect):
        with client_with_token.websocket_connect("/api/ws/voice-events?token=wrong"):
            pass


def test_ws_token_configured_accepts_correct_token(client_with_token):
    with client_with_token.websocket_connect("/api/ws/voice-events?token=secret-token"):
        pass


def test_non_loopback_host_without_token_refuses_to_start(tmp_path, monkeypatch):
    monkeypatch.setenv("BRUCE_SERVER__HOST", "0.0.0.0")
    app = _build_app(monkeypatch, tmp_path)
    with pytest.raises(RuntimeError, match="Refusing to start"):
        with TestClient(app):
            pass
    get_settings.cache_clear()


def test_non_loopback_host_with_token_starts_fine(tmp_path, monkeypatch):
    monkeypatch.setenv("BRUCE_SERVER__HOST", "0.0.0.0")
    monkeypatch.setenv("BRUCE_SERVER__API_TOKEN", "secret-token")
    app = _build_app(monkeypatch, tmp_path)
    with TestClient(app) as test_client:
        resp = test_client.get("/api/skills", headers={"Authorization": "Bearer secret-token"})
        assert resp.status_code == 200
    get_settings.cache_clear()
