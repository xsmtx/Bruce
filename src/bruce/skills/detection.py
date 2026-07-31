"""Repeated tool-call sequence detection: the first real piece of
"detect repeated workflows" (Phase 7's defining feature). Still no Skill
concept, no asking the user, no saving -- just detection.

A "pattern" here is an exact N-gram match over tool *names* (not
arguments -- a "check git status -> run tests -> commit -> push"
workflow is the same workflow whether the commit message differs each
time), occurring more than once, never crossing a session boundary (two
unrelated sessions calling the same single tool once each isn't a
workflow, it's coincidence). Intentionally the simplest defensible first
algorithm -- exact match, not fuzzy/semantic, not argument-aware.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any


@dataclass
class DetectedPattern:
    tool_sequence: tuple[str, ...]
    occurrences: int
    session_ids: list[str] = field(default_factory=list)


def find_repeated_sequences(
    entries: list[dict[str, Any]],
    sequence_length: int = 3,
    min_occurrences: int = 2,
) -> list[DetectedPattern]:
    """`entries` must be in chronological order (oldest first) --
    `ToolCallHistory.list_all_chronological()`'s shape."""
    by_session: dict[str, list[str]] = defaultdict(list)
    for entry in entries:
        by_session[entry["session_id"]].append(entry["tool_name"])

    occurrence_sessions: dict[tuple[str, ...], list[str]] = defaultdict(list)
    for session_id, tool_names in by_session.items():
        for start in range(len(tool_names) - sequence_length + 1):
            window = tuple(tool_names[start : start + sequence_length])
            occurrence_sessions[window].append(session_id)

    patterns = [
        DetectedPattern(
            tool_sequence=sequence,
            occurrences=len(sessions),
            session_ids=sorted(set(sessions)),
        )
        for sequence, sessions in occurrence_sessions.items()
        if len(sessions) >= min_occurrences
    ]
    patterns.sort(key=lambda p: p.occurrences, reverse=True)
    return patterns
