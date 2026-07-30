from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from bruce.core.config import get_settings
from tests.conftest import FakeVectorStore, StubProvider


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


def test_health_reports_configured_model(client):
    resp = client.get("/api/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["llm_model"]


def test_plugins_lists_builtins(client):
    resp = client.get("/api/plugins")
    assert resp.status_code == 200
    keys = {p["key"] for p in resp.json()}
    assert {"datetime", "system_info"} <= keys


def test_chat_streams_sse_response(client):
    resp = client.post("/api/chat", json={"session_id": "s1", "message": "hi"})
    assert resp.status_code == 200
    assert "event: chunk" in resp.text or "event: done" in resp.text
    assert "Hello" in resp.text
    assert "event: done" in resp.text


def test_memory_facts_starts_empty(client):
    resp = client.get("/api/memory/facts")
    assert resp.status_code == 200
    assert resp.json() == []


def test_delete_nonexistent_fact_returns_404(client):
    resp = client.delete("/api/memory/facts/does-not-exist")
    assert resp.status_code == 404
