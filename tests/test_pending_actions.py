from __future__ import annotations

import pytest

from bruce.automation.pending_actions import PendingActionManager
from bruce.automation.safety import SafetyLevel
from bruce.core.events import EventBus
from bruce.plugins.manager import PluginManager


@pytest.fixture
async def plugin_manager():
    manager = PluginManager(enabled=["datetime"])
    await manager.load_enabled()
    return manager


@pytest.fixture
def manager(sqlite_store, plugin_manager):
    return PendingActionManager(sqlite_store, plugin_manager, EventBus())


def test_create_returns_pending_status(manager):
    action = manager.create("s1", "get_current_datetime", {}, SafetyLevel.HIGH)
    assert action["status"] == "pending"
    assert action["tool_name"] == "get_current_datetime"
    assert action["arguments"] == {}
    assert action["safety_level"] == "HIGH"
    assert action["resolved_at"] is None


def test_list_pending_filters_by_session(manager):
    manager.create("s1", "get_current_datetime", {}, SafetyLevel.HIGH)
    manager.create("s2", "get_current_datetime", {}, SafetyLevel.HIGH)

    assert len(manager.list_pending()) == 2
    assert len(manager.list_pending(session_id="s1")) == 1
    assert manager.list_pending(session_id="s1")[0]["session_id"] == "s1"


async def test_approve_executes_the_tool_and_records_result(manager):
    action = manager.create("s1", "get_current_datetime", {}, SafetyLevel.HIGH)

    resolved = await manager.approve(action["id"])

    assert resolved["status"] == "executed"
    assert resolved["result"]  # a real datetime string came back
    assert resolved["resolved_at"] is not None
    assert manager.list_pending() == []  # no longer pending


async def test_deny_does_not_execute_the_tool(manager):
    action = manager.create("s1", "delete_file", {"path": "does-not-matter"}, SafetyLevel.HIGH)

    resolved = await manager.deny(action["id"])

    assert resolved["status"] == "denied"
    assert resolved["result"] is None
    assert manager.list_pending() == []


async def test_approve_unknown_action_raises(manager):
    with pytest.raises(ValueError, match="No such pending action"):
        await manager.approve("does-not-exist")


async def test_double_resolve_raises(manager):
    action = manager.create("s1", "get_current_datetime", {}, SafetyLevel.HIGH)
    await manager.approve(action["id"])

    with pytest.raises(ValueError, match="already resolved"):
        await manager.approve(action["id"])


async def test_resolved_events_are_published(sqlite_store, plugin_manager):
    bus = EventBus()
    received = []
    bus.subscribe("automation.action_resolved", lambda e: received.append(e.payload))
    manager = PendingActionManager(sqlite_store, plugin_manager, bus)

    action = manager.create("s1", "get_current_datetime", {}, SafetyLevel.HIGH)
    await manager.approve(action["id"])

    assert len(received) == 1
    assert received[0]["status"] == "executed"
