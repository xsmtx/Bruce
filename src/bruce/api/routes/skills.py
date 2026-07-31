"""Phase 7: read access to the persistent tool-call history (slice 1) and
repeated-sequence detection over it (slice 2). No Skill concept yet --
this just exposes the data and the detector future Phase 7 work builds on.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from bruce.api.deps import get_container
from bruce.api.schemas import DetectedPatternOut, ToolCallLogOut
from bruce.core.di import Container
from bruce.skills.detection import find_repeated_sequences

router = APIRouter()


@router.get("/skills/history", response_model=list[ToolCallLogOut])
async def get_tool_call_history(
    session_id: str | None = None,
    limit: int = 100,
    container: Container = Depends(get_container),
) -> list[dict]:
    return container.tool_call_history.list_recent(session_id=session_id, limit=limit)


@router.get("/skills/patterns", response_model=list[DetectedPatternOut])
async def get_detected_patterns(
    sequence_length: int = 3,
    min_occurrences: int = 2,
    container: Container = Depends(get_container),
) -> list[DetectedPatternOut]:
    entries = container.tool_call_history.list_all_chronological()
    patterns = find_repeated_sequences(
        entries, sequence_length=sequence_length, min_occurrences=min_occurrences
    )
    return [
        DetectedPatternOut(
            tool_sequence=list(p.tool_sequence),
            occurrences=p.occurrences,
            session_ids=p.session_ids,
        )
        for p in patterns
    ]
