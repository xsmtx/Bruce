"""api/routes/skills.py tests: GET /api/skills/history returns real logged
entries through a real running app after a real tool call, matching
test_api_system.py's "exercise the real thing" style."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from bruce.ai.providers.base import AssistantMessage, ToolCallRequest
from bruce.core.config import get_settings
from tests.conftest import FakeVectorStore, QueuedStubProvider


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("BRUCE_MEMORY__SQLITE_PATH", str(tmp_path / "test.db"))
    monkeypatch.setenv("BRUCE_MEMORY__CHROMA_PATH", str(tmp_path / "chroma"))
    get_settings.cache_clear()

    import bruce.main as main_module

    provider = QueuedStubProvider(
        responses=[
            AssistantMessage(
                content="",
                tool_calls=[ToolCallRequest(id="0", name="get_current_datetime", arguments={})],
            ),
            AssistantMessage(content="It's now.", tool_calls=[]),
        ],
        final_reply="It's right now!",
    )
    monkeypatch.setattr(main_module, "build_provider", lambda config: provider)
    monkeypatch.setattr(main_module, "VectorStore", FakeVectorStore)

    app = main_module.create_app()
    with TestClient(app) as test_client:
        yield test_client

    get_settings.cache_clear()


def test_history_reflects_a_real_tool_call_after_a_chat_turn(client):
    resp = client.post("/api/chat", json={"session_id": "s1", "message": "what time is it"})
    assert resp.status_code == 200

    history_resp = client.get("/api/skills/history")
    assert history_resp.status_code == 200
    entries = history_resp.json()
    assert len(entries) == 1
    assert entries[0]["session_id"] == "s1"
    assert entries[0]["tool_name"] == "get_current_datetime"
    assert entries[0]["required_confirmation"] is False


def test_history_filters_by_session_id_query_param(client):
    client.post("/api/chat", json={"session_id": "s1", "message": "what time is it"})

    same_session = client.get("/api/skills/history", params={"session_id": "s1"})
    assert len(same_session.json()) == 1

    other_session = client.get("/api/skills/history", params={"session_id": "s2"})
    assert other_session.json() == []


def test_history_starts_empty(client):
    resp = client.get("/api/skills/history")
    assert resp.status_code == 200
    assert resp.json() == []
