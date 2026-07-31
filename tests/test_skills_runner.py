"""skills/runner.py tests: real PluginManager, real PendingActionManager,
real ToolCallHistory -- not mocked, since the whole point of this module
is exercising the real confirmation gate correctly."""

from __future__ import annotations

import pytest

from bruce.automation.pending_actions import PendingActionManager
from bruce.core.events import EventBus
from bruce.plugins.manager import PluginManager
from bruce.skills.history import ToolCallHistory
from bruce.skills.runner import run_skill
from bruce.skills.store import SkillStore


@pytest.fixture
async def plugin_manager():
    manager = PluginManager(enabled=["datetime", "terminal"])
    await manager.load_enabled()
    return manager


@pytest.fixture
def pending_actions(sqlite_store, plugin_manager):
    return PendingActionManager(sqlite_store, plugin_manager, EventBus())


@pytest.fixture
def tool_call_history(sqlite_store):
    return ToolCallHistory(sqlite_store)


@pytest.fixture
def skill_store(sqlite_store, plugin_manager):
    return SkillStore(sqlite_store, plugin_manager)


async def test_read_only_step_executes_immediately_and_is_recorded(
    plugin_manager, pending_actions, tool_call_history, skill_store
):
    skill = skill_store.create("check time", ["get_current_datetime"])

    result = await run_skill(
        skill=skill,
        arguments=[{}],
        session_id="s1",
        plugins=plugin_manager,
        pending_actions=pending_actions,
        tool_call_history=tool_call_history,
    )

    assert result["completed"] is True
    assert len(result["steps"]) == 1
    assert result["steps"][0]["status"] == "executed"
    assert result["steps"][0]["result"]  # a real datetime string came back
    assert result["steps"][0]["pending_action_id"] is None

    logged = tool_call_history.list_recent(session_id="s1")
    assert len(logged) == 1
    assert logged[0]["tool_name"] == "get_current_datetime"
    assert logged[0]["required_confirmation"] is False


async def test_confirmation_required_step_halts_and_creates_pending_action(
    plugin_manager, pending_actions, tool_call_history, skill_store
):
    skill = skill_store.create("run a command", ["run_shell_command"])

    result = await run_skill(
        skill=skill,
        arguments=[{"command": "dir", "shell": "cmd"}],
        session_id="s1",
        plugins=plugin_manager,
        pending_actions=pending_actions,
        tool_call_history=tool_call_history,
    )

    assert result["completed"] is False
    assert len(result["steps"]) == 1
    step = result["steps"][0]
    assert step["status"] == "deferred"
    assert step["result"] is None
    assert step["pending_action_id"] is not None

    pending_list = pending_actions.list_pending("s1")
    assert len(pending_list) == 1
    assert pending_list[0]["id"] == step["pending_action_id"]
    assert pending_list[0]["tool_name"] == "run_shell_command"

    logged = tool_call_history.list_recent(session_id="s1")
    assert len(logged) == 1
    assert logged[0]["required_confirmation"] is True


async def test_steps_after_a_halt_never_run(
    plugin_manager, pending_actions, tool_call_history, skill_store
):
    skill = skill_store.create(
        "check time then run a command", ["get_current_datetime", "run_shell_command"]
    )

    result = await run_skill(
        skill=skill,
        arguments=[{}, {"command": "dir", "shell": "cmd"}],
        session_id="s1",
        plugins=plugin_manager,
        pending_actions=pending_actions,
        tool_call_history=tool_call_history,
    )

    assert result["completed"] is False
    assert len(result["steps"]) == 2
    assert result["steps"][0]["status"] == "executed"
    assert result["steps"][1]["status"] == "deferred"

    # Only one real tool call happened -- the second step never executed,
    # only deferred.
    logged = tool_call_history.list_recent(session_id="s1")
    assert len(logged) == 2
    assert {entry["tool_name"] for entry in logged} == {
        "get_current_datetime",
        "run_shell_command",
    }
    deferred_entry = next(e for e in logged if e["tool_name"] == "run_shell_command")
    assert deferred_entry["required_confirmation"] is True


async def test_mismatched_arguments_length_raises(
    plugin_manager, pending_actions, tool_call_history, skill_store
):
    skill = skill_store.create(
        "check time then run a command", ["get_current_datetime", "run_shell_command"]
    )

    with pytest.raises(ValueError, match="exactly 2 entries"):
        await run_skill(
            skill=skill,
            arguments=[{}],  # only one, skill has two steps
            session_id="s1",
            plugins=plugin_manager,
            pending_actions=pending_actions,
            tool_call_history=tool_call_history,
        )
