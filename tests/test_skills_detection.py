"""Pure-function tests for skills/detection.py -- no database, matching
this project's convention for testing pure logic directly (voice/dsp.py's
compute_level, system_info_plugin.py's collectors)."""

from __future__ import annotations

from bruce.skills.detection import find_repeated_sequences


def _entry(session_id: str, tool_name: str) -> dict:
    return {"session_id": session_id, "tool_name": tool_name}


def _entries(session_id: str, tool_names: list[str]) -> list[dict]:
    return [_entry(session_id, name) for name in tool_names]


def test_no_patterns_below_min_occurrences():
    entries = _entries("s1", ["A", "B", "C"])

    result = find_repeated_sequences(entries, sequence_length=3, min_occurrences=2)

    assert result == []


def test_sequence_repeated_twice_within_one_session_is_detected():
    entries = _entries("s1", ["A", "B", "C", "A", "B", "C"])

    result = find_repeated_sequences(entries, sequence_length=3, min_occurrences=2)

    assert len(result) == 1
    assert result[0].tool_sequence == ("A", "B", "C")
    assert result[0].occurrences == 2
    assert result[0].session_ids == ["s1"]


def test_sequence_split_across_two_sessions_is_detected_with_both_session_ids():
    entries = _entries("s1", ["A", "B", "C"]) + _entries("s2", ["A", "B", "C"])

    result = find_repeated_sequences(entries, sequence_length=3, min_occurrences=2)

    assert len(result) == 1
    assert result[0].occurrences == 2
    assert result[0].session_ids == ["s1", "s2"]


def test_sequence_never_matches_across_a_session_boundary():
    # session s1 ends with [..., X, Y]; session s2 starts with [Y, Z, ...]
    # -- [X, Y] followed by [Y, Z] must never be treated as a 2-gram
    # candidate spanning the boundary.
    entries = _entries("s1", ["P", "X", "Y"]) + _entries("s2", ["Y", "Z", "Q"])

    result = find_repeated_sequences(entries, sequence_length=2, min_occurrences=1)

    sequences = {p.tool_sequence for p in result}
    assert ("Y", "Z") in sequences  # within s2, valid
    assert ("X", "Y") in sequences  # within s1, valid
    # No 2-gram should combine the last tool of s1 with the first of s2
    # in a way that implies contiguity across sessions.
    assert all(p.session_ids in (["s1"], ["s2"]) for p in result)


def test_sequence_length_parameter_changes_window_size():
    entries = _entries("s1", ["A", "B", "A", "B"])

    two_gram = find_repeated_sequences(entries, sequence_length=2, min_occurrences=2)
    four_gram = find_repeated_sequences(entries, sequence_length=4, min_occurrences=2)

    assert any(p.tool_sequence == ("A", "B") for p in two_gram)
    assert four_gram == []  # only one 4-length window exists, can't repeat


def test_min_occurrences_parameter_filters_results():
    entries = _entries("s1", ["A", "B", "A", "B", "A", "B"])

    result_min_2 = find_repeated_sequences(entries, sequence_length=2, min_occurrences=2)
    result_min_5 = find_repeated_sequences(entries, sequence_length=2, min_occurrences=5)

    assert any(p.tool_sequence == ("A", "B") for p in result_min_2)
    assert result_min_5 == []


def test_results_sorted_by_occurrences_descending():
    entries = (
        _entries("s1", ["A", "B"])
        + _entries("s2", ["A", "B"])
        + _entries("s3", ["A", "B"])
        + _entries("s4", ["C", "D"])
        + _entries("s5", ["C", "D"])
    )

    result = find_repeated_sequences(entries, sequence_length=2, min_occurrences=2)

    assert [p.tool_sequence for p in result] == [("A", "B"), ("C", "D")]
    assert result[0].occurrences == 3
    assert result[1].occurrences == 2
