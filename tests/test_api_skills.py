"""api/routes/skills.py tests: GET /api/skills/history returns real logged
entries through a real running app after a real tool call, matching
test_api_system.py's "exercise the real thing" style."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from bruce.ai.providers.base import AssistantMessage, ToolCallRequest
from bruce.core.config import get_settings
from tests.conftest import FakeVectorStore, QueuedStubProvider, StubProvider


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


@pytest.fixture
def client_with_repeatable_provider(tmp_path, monkeypatch):
    """A separate fixture (not `client`) since detecting a repeated
    sequence needs enough queued responses for two full chat turns, each
    producing the same tool call -- and, critically, a *separate* provider
    for the memory classifier's own .chat() call, or it would silently
    steal queue slots meant for the tool-chain rounds (same pitfall
    test_agent_coordinator.py's QueuedStubProvider docstring warns about)."""
    monkeypatch.setenv("BRUCE_MEMORY__SQLITE_PATH", str(tmp_path / "test.db"))
    monkeypatch.setenv("BRUCE_MEMORY__CHROMA_PATH", str(tmp_path / "chroma"))
    monkeypatch.setenv("BRUCE_MEMORY__CLASSIFIER_MODEL", "a-different-classifier-model")
    get_settings.cache_clear()

    import bruce.main as main_module

    one_turn = [
        AssistantMessage(
            content="",
            tool_calls=[ToolCallRequest(id="0", name="get_current_datetime", arguments={})],
        ),
        AssistantMessage(content="It's now.", tool_calls=[]),
    ]
    provider = QueuedStubProvider(responses=one_turn * 2, final_reply="It's right now!")
    classifier_provider = StubProvider(reply='{"remember": false}')

    def fake_build_provider(config):
        return classifier_provider if config.model == "a-different-classifier-model" else provider

    monkeypatch.setattr(main_module, "build_provider", fake_build_provider)
    monkeypatch.setattr(main_module, "VectorStore", FakeVectorStore)

    app = main_module.create_app()
    with TestClient(app) as test_client:
        yield test_client

    get_settings.cache_clear()


def test_patterns_detects_a_real_repeated_sequence_after_two_chat_turns(
    client_with_repeatable_provider,
):
    client = client_with_repeatable_provider
    client.post("/api/chat", json={"session_id": "s1", "message": "what time is it"})
    client.post("/api/chat", json={"session_id": "s1", "message": "what time is it now"})

    resp = client.get("/api/skills/patterns", params={"sequence_length": 1, "min_occurrences": 2})
    assert resp.status_code == 200
    patterns = resp.json()
    assert len(patterns) == 1
    assert patterns[0]["tool_sequence"] == ["get_current_datetime"]
    assert patterns[0]["occurrences"] == 2
    assert patterns[0]["session_ids"] == ["s1"]


def test_patterns_empty_when_nothing_repeats(client):
    client.post("/api/chat", json={"session_id": "s1", "message": "what time is it"})

    resp = client.get("/api/skills/patterns")
    assert resp.status_code == 200
    assert resp.json() == []


def test_skill_create_list_delete_round_trip(client):
    create_resp = client.post(
        "/api/skills",
        json={"name": "check time", "tool_sequence": ["get_current_datetime"]},
    )
    assert create_resp.status_code == 200
    created = create_resp.json()
    assert created["safety_level"] == "READ_ONLY"
    assert created["requires_confirmation"] is False

    list_resp = client.get("/api/skills")
    assert list_resp.status_code == 200
    assert len(list_resp.json()) == 1
    assert list_resp.json()[0]["id"] == created["id"]

    delete_resp = client.delete(f"/api/skills/{created['id']}")
    assert delete_resp.status_code == 200
    assert delete_resp.json() == {"deleted": True}
    assert client.get("/api/skills").json() == []


def test_skill_delete_unknown_id_returns_404(client):
    resp = client.delete("/api/skills/does-not-exist")
    assert resp.status_code == 404


def test_skill_create_rejects_empty_tool_sequence(client):
    resp = client.post("/api/skills", json={"name": "empty", "tool_sequence": []})
    assert resp.status_code == 422  # Pydantic min_length=1 validation


def test_patterns_already_saved_flag_reflects_real_skill_creation(
    client_with_repeatable_provider,
):
    client = client_with_repeatable_provider
    client.post("/api/chat", json={"session_id": "s1", "message": "what time is it"})
    client.post("/api/chat", json={"session_id": "s1", "message": "what time is it now"})

    before = client.get(
        "/api/skills/patterns", params={"sequence_length": 1, "min_occurrences": 2}
    ).json()
    assert before[0]["already_saved"] is False

    client.post(
        "/api/skills",
        json={"name": "check time twice", "tool_sequence": ["get_current_datetime"]},
    )

    after = client.get(
        "/api/skills/patterns", params={"sequence_length": 1, "min_occurrences": 2}
    ).json()
    assert after[0]["already_saved"] is True


def test_run_a_read_only_skill_completes_immediately(client):
    skill = client.post(
        "/api/skills",
        json={"name": "check time", "tool_sequence": ["get_current_datetime"]},
    ).json()

    resp = client.post(
        f"/api/skills/{skill['id']}/run",
        json={"session_id": "s1", "arguments": [{}]},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["completed"] is True
    assert body["steps"][0]["status"] == "executed"
    assert body["steps"][0]["result"]  # a real datetime string


def test_run_a_high_risk_skill_halts_and_can_be_approved_through_the_real_confirmation_flow(
    client,
):
    skill = client.post(
        "/api/skills",
        json={"name": "run a command", "tool_sequence": ["run_shell_command"]},
    ).json()

    run_resp = client.post(
        f"/api/skills/{skill['id']}/run",
        json={"session_id": "s1", "arguments": [{"command": "dir", "shell": "cmd"}]},
    )
    assert run_resp.status_code == 200
    run_body = run_resp.json()
    assert run_body["completed"] is False
    assert run_body["steps"][0]["status"] == "deferred"
    pending_id = run_body["steps"][0]["pending_action_id"]
    assert pending_id is not None

    # Proves genuine interop, not just that each system independently
    # claims to work: approve through the real, already-existing
    # confirmation route and confirm it actually executed for real.
    approve_resp = client.post(f"/api/actions/{pending_id}/approve")
    assert approve_resp.status_code == 200
    approved = approve_resp.json()
    assert approved["status"] == "executed"
    assert approved["result"]  # real stdout came back


def test_run_unknown_skill_returns_404(client):
    resp = client.post("/api/skills/does-not-exist/run", json={"session_id": "s1", "arguments": []})
    assert resp.status_code == 404


def test_run_with_mismatched_arguments_length_returns_400(client):
    skill = client.post(
        "/api/skills",
        json={"name": "check time", "tool_sequence": ["get_current_datetime"]},
    ).json()

    resp = client.post(
        f"/api/skills/{skill['id']}/run",
        json={"session_id": "s1", "arguments": []},  # skill needs 1, gave 0
    )
    assert resp.status_code == 400
