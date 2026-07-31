"""Confirms agent.architecture_decided / agent.plan_created /
agent.review_verdict publish correctly on the real EventBus, mirroring
test_pending_actions.py's test_resolved_events_are_published style — the
same events /ws/agent-events (api/routes/agents.py) forwards to the
frontend."""

from __future__ import annotations

from types import SimpleNamespace

from bruce.agents.coordinator import AgentCoordinator, AgentRunStatus
from bruce.ai.providers.base import AssistantMessage, ChatMessage
from bruce.api.routes.agents import get_active_agent_runs
from bruce.automation.pending_actions import PendingActionManager
from bruce.core.events import EventBus
from bruce.plugins.manager import PluginManager
from bruce.skills.history import ToolCallHistory


async def test_plan_created_and_review_verdict_events_are_published(
    sqlite_store, make_queued_stub_provider
):
    plugin_manager = PluginManager(enabled=[])
    await plugin_manager.load_enabled()
    bus = EventBus()
    received: list[tuple[str, dict]] = []
    for topic in ("agent.architecture_decided", "agent.plan_created", "agent.review_verdict"):
        bus.subscribe(topic, lambda e: received.append((e.topic, e.payload)))

    pending = PendingActionManager(sqlite_store, plugin_manager, bus)
    provider = make_queued_stub_provider(
        responses=[
            AssistantMessage(
                content="Straightforward approach.\nSECURITY_REVIEW: NO", tool_calls=[]
            ),  # Architect
            AssistantMessage(content="1. Answer the question.", tool_calls=[]),  # Planner
            AssistantMessage(
                content="Here's the answer.", tool_calls=[]
            ),  # Coder (immediate_reply)
            AssistantMessage(content="PASS", tool_calls=[]),  # Reviewer
        ],
        final_reply="Final synthesized answer.",
    )
    coordinator = AgentCoordinator(
        provider, plugin_manager, pending, bus, ToolCallHistory(sqlite_store)
    )

    chunks = [
        c
        async for c in coordinator.run(
            "s1",
            "answer this multi part question thoroughly please",
            [ChatMessage(role="user", content="answer this multi part question thoroughly please")],
        )
    ]

    assert "".join(chunks)
    assert len(received) == 3
    assert received[0][0] == "agent.architecture_decided"
    assert received[0][1]["security_review"] is False
    assert received[1] == (
        "agent.plan_created",
        {"session_id": "s1", "plan": "1. Answer the question.", "executor": "coder"},
    )
    assert received[2][0] == "agent.review_verdict"
    assert received[2][1]["session_id"] == "s1"
    assert received[2][1]["round"] == 0
    assert received[2][1]["passed"] is True


async def test_ws_agent_events_route_forwards_published_events(tmp_path, monkeypatch):
    """A thin route-level check that /ws/agent-events actually subscribes
    to the event bus and forwards messages, mirroring how the real
    frontend consumes it (see web/static/app.js's connectAgentEvents)."""
    from fastapi.testclient import TestClient

    from bruce.core.config import get_settings

    monkeypatch.setenv("BRUCE_MEMORY__SQLITE_PATH", str(tmp_path / "test.db"))
    monkeypatch.setenv("BRUCE_MEMORY__CHROMA_PATH", str(tmp_path / "chroma"))
    get_settings.cache_clear()

    import bruce.main as main_module
    from tests.conftest import FakeVectorStore, StubProvider

    monkeypatch.setattr(main_module, "build_provider", lambda config: StubProvider(reply="Hello!"))
    monkeypatch.setattr(main_module, "VectorStore", FakeVectorStore)

    app = main_module.create_app()
    with TestClient(app) as client:
        with client.websocket_connect("/api/ws/agent-events") as ws:
            container = client.app.state.container
            await container.event_bus.publish(
                "agent.plan_created", {"session_id": "s1", "plan": "1. Do a thing."}
            )
            message = ws.receive_json()
            assert message["topic"] == "agent.plan_created"
            assert message["payload"]["plan"] == "1. Do a thing."

    get_settings.cache_clear()


async def test_active_agent_runs_reports_disabled_when_agents_off_by_default(tmp_path, monkeypatch):
    """agents.enabled defaults to false (Container.agent_coordinator is
    None) -- confirms GET /api/agents/active reports that honestly rather
    than silently returning an empty-but-misleading "enabled" response."""
    from fastapi.testclient import TestClient

    from bruce.core.config import get_settings

    monkeypatch.setenv("BRUCE_MEMORY__SQLITE_PATH", str(tmp_path / "test.db"))
    monkeypatch.setenv("BRUCE_MEMORY__CHROMA_PATH", str(tmp_path / "chroma"))
    get_settings.cache_clear()

    import bruce.main as main_module
    from tests.conftest import FakeVectorStore, StubProvider

    monkeypatch.setattr(main_module, "build_provider", lambda config: StubProvider(reply="Hello!"))
    monkeypatch.setattr(main_module, "VectorStore", FakeVectorStore)

    app = main_module.create_app()
    with TestClient(app) as client:
        resp = client.get("/api/agents/active")
        assert resp.status_code == 200
        assert resp.json() == {"enabled": False, "runs": []}

    get_settings.cache_clear()


async def test_active_agent_runs_reports_enabled_with_real_run(sqlite_store):
    plugin_manager = PluginManager(enabled=[])
    await plugin_manager.load_enabled()
    bus = EventBus()
    pending = PendingActionManager(sqlite_store, plugin_manager, bus)
    coordinator = AgentCoordinator(
        provider=None,
        plugins=plugin_manager,
        pending_actions=pending,
        event_bus=bus,
        tool_call_history=ToolCallHistory(sqlite_store),
    )
    coordinator._active_runs["s1"] = AgentRunStatus(
        session_id="s1", phase="reviewing", executor="coder", round=0
    )
    container = SimpleNamespace(agent_coordinator=coordinator)

    result = await get_active_agent_runs(container=container)

    assert result.enabled is True
    assert len(result.runs) == 1
    assert result.runs[0].session_id == "s1"
    assert result.runs[0].phase == "reviewing"
    assert result.runs[0].executor == "coder"
    assert result.runs[0].round == 0
