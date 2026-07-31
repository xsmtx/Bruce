"""Phase 7: read access to the persistent tool-call history (slice 1),
repeated-sequence detection over it (slice 2), the Skill data model
(slice 3) -- create/list/delete a named, safety-classified tool-call
sequence -- and Skill execution (slice 4). No automatic "ask the user"
trigger -- that needs a UI/voice surface that doesn't exist yet; this is
the storage/execution layer a future asker will call into.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from bruce.api.deps import get_container
from bruce.api.schemas import (
    DetectedPatternOut,
    SkillCreateIn,
    SkillOut,
    SkillRunIn,
    SkillRunOut,
    ToolCallLogOut,
)
from bruce.core.di import Container
from bruce.skills.detection import find_repeated_sequences
from bruce.skills.runner import run_skill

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
            already_saved=container.skill_store.exists_for_sequence(p.tool_sequence),
        )
        for p in patterns
    ]


@router.post("/skills", response_model=SkillOut)
async def create_skill(body: SkillCreateIn, container: Container = Depends(get_container)) -> dict:
    return container.skill_store.create(
        name=body.name,
        tool_sequence=body.tool_sequence,
        rollback_notes=body.rollback_notes,
        source=body.source,
    )


@router.get("/skills", response_model=list[SkillOut])
async def list_skills(container: Container = Depends(get_container)) -> list[dict]:
    return container.skill_store.list_all()


@router.delete("/skills/{skill_id}")
async def delete_skill(
    skill_id: str, container: Container = Depends(get_container)
) -> dict[str, bool]:
    deleted = container.skill_store.delete(skill_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Skill not found")
    return {"deleted": True}


@router.post("/skills/{skill_id}/run", response_model=SkillRunOut)
async def run_skill_route(
    skill_id: str, body: SkillRunIn, container: Container = Depends(get_container)
) -> dict:
    skill = container.skill_store.get(skill_id)
    if skill is None:
        raise HTTPException(status_code=404, detail="Skill not found")

    try:
        return await run_skill(
            skill=skill,
            arguments=body.arguments,
            session_id=body.session_id,
            plugins=container.plugin_manager,
            pending_actions=container.pending_actions,
            tool_call_history=container.tool_call_history,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
