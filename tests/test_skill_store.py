from __future__ import annotations

import pytest

from bruce.plugins.manager import PluginManager
from bruce.skills.store import SkillStore


@pytest.fixture
async def plugin_manager():
    manager = PluginManager(enabled=["datetime", "terminal"])
    await manager.load_enabled()
    return manager


@pytest.fixture
def store(sqlite_store, plugin_manager):
    return SkillStore(sqlite_store, plugin_manager)


def test_create_derives_read_only_from_a_single_read_only_tool(store):
    skill = store.create("check time", ["get_current_datetime"])
    assert skill["safety_level"] == "READ_ONLY"
    assert skill["requires_confirmation"] is False
    assert skill["tool_sequence"] == ["get_current_datetime"]
    assert skill["source"] == "manual"


def test_create_derives_high_from_a_high_risk_tool(store):
    skill = store.create("run a command", ["run_shell_command"])
    assert skill["safety_level"] == "HIGH"
    assert skill["requires_confirmation"] is True


def test_create_uses_the_max_safety_level_across_the_sequence(store):
    skill = store.create("mixed", ["get_current_datetime", "run_shell_command"])
    assert skill["safety_level"] == "HIGH"  # the riskier of the two wins


def test_create_defaults_unknown_tool_name_to_high(store):
    skill = store.create("typo'd tool", ["this_tool_does_not_exist"])
    assert skill["safety_level"] == "HIGH"
    assert skill["requires_confirmation"] is True


def test_create_rejects_empty_tool_sequence(store):
    with pytest.raises(ValueError, match="must not be empty"):
        store.create("nothing", [])


def test_create_stores_rollback_notes_and_source(store):
    skill = store.create(
        "deploy", ["run_shell_command"], rollback_notes="git revert HEAD", source="detected"
    )
    assert skill["rollback_notes"] == "git revert HEAD"
    assert skill["source"] == "detected"


def test_list_all_returns_newest_first(store):
    first = store.create("first", ["get_current_datetime"])
    second = store.create("second", ["get_current_datetime"])

    ids = [s["id"] for s in store.list_all()]
    assert ids == [second["id"], first["id"]]


def test_get_returns_the_matching_skill(store):
    skill = store.create("check time", ["get_current_datetime"])

    found = store.get(skill["id"])
    assert found is not None
    assert found["id"] == skill["id"]
    assert found["name"] == skill["name"]
    assert found["tool_sequence"] == skill["tool_sequence"]
    assert found["safety_level"] == skill["safety_level"]


def test_get_unknown_id_returns_none(store):
    assert store.get("does-not-exist") is None


def test_delete_removes_and_returns_true(store):
    skill = store.create("temp", ["get_current_datetime"])

    assert store.delete(skill["id"]) is True
    assert store.list_all() == []


def test_delete_unknown_id_returns_false(store):
    assert store.delete("does-not-exist") is False


def test_exists_for_sequence_matches_exactly(store):
    store.create("a then b", ["tool_a", "tool_b"])

    assert store.exists_for_sequence(["tool_a", "tool_b"]) is True
    assert store.exists_for_sequence(("tool_a", "tool_b")) is True  # tuple input too
    assert store.exists_for_sequence(["tool_b", "tool_a"]) is False  # order matters
    assert store.exists_for_sequence(["tool_a"]) is False
