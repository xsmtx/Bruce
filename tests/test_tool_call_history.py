from __future__ import annotations

import pytest

from bruce.skills.history import ToolCallHistory


@pytest.fixture
def history(sqlite_store):
    return ToolCallHistory(sqlite_store)


def test_record_writes_a_row_with_the_right_fields(history):
    history.record("s1", "get_current_datetime", {"tz": "UTC"}, "READ_ONLY", False)

    rows = history.list_recent()
    assert len(rows) == 1
    row = rows[0]
    assert row["session_id"] == "s1"
    assert row["tool_name"] == "get_current_datetime"
    assert row["arguments"] == {"tz": "UTC"}
    assert row["safety_level"] == "READ_ONLY"
    assert row["required_confirmation"] is False
    assert row["created_at"]


def test_record_captures_required_confirmation_true(history):
    history.record("s1", "delete_file", {"path": "x.txt"}, "HIGH", True)

    row = history.list_recent()[0]
    assert row["required_confirmation"] is True


def test_list_recent_returns_newest_first(history):
    history.record("s1", "tool_a", {}, "READ_ONLY", False)
    history.record("s1", "tool_b", {}, "READ_ONLY", False)
    history.record("s1", "tool_c", {}, "READ_ONLY", False)

    names = [row["tool_name"] for row in history.list_recent()]
    assert names == ["tool_c", "tool_b", "tool_a"]


def test_list_recent_respects_limit(history):
    for i in range(5):
        history.record("s1", f"tool_{i}", {}, "READ_ONLY", False)

    assert len(history.list_recent(limit=2)) == 2


def test_list_recent_filters_by_session_id(history):
    history.record("s1", "tool_a", {}, "READ_ONLY", False)
    history.record("s2", "tool_b", {}, "READ_ONLY", False)

    rows = history.list_recent(session_id="s1")
    assert len(rows) == 1
    assert rows[0]["tool_name"] == "tool_a"


def test_list_recent_with_no_entries_returns_empty_list(history):
    assert history.list_recent() == []


def test_list_all_chronological_returns_oldest_first(history):
    history.record("s1", "tool_a", {}, "READ_ONLY", False)
    history.record("s1", "tool_b", {}, "READ_ONLY", False)
    history.record("s1", "tool_c", {}, "READ_ONLY", False)

    names = [row["tool_name"] for row in history.list_all_chronological()]
    assert names == ["tool_a", "tool_b", "tool_c"]


def test_list_all_chronological_is_unlimited(history):
    for i in range(150):
        history.record("s1", f"tool_{i}", {}, "READ_ONLY", False)

    assert len(history.list_all_chronological()) == 150


def test_list_all_chronological_filters_by_session_id(history):
    history.record("s1", "tool_a", {}, "READ_ONLY", False)
    history.record("s2", "tool_b", {}, "READ_ONLY", False)

    rows = history.list_all_chronological(session_id="s1")
    assert len(rows) == 1
    assert rows[0]["tool_name"] == "tool_a"


def test_list_all_chronological_with_no_entries_returns_empty_list(history):
    assert history.list_all_chronological() == []
