"""Phase 7 slice 1: read access to the persistent tool-call history.
No detection or Skill concept yet -- this just exposes the data source
future Phase 7 work will read from."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from bruce.api.deps import get_container
from bruce.api.schemas import ToolCallLogOut
from bruce.core.di import Container

router = APIRouter()


@router.get("/skills/history", response_model=list[ToolCallLogOut])
async def get_tool_call_history(
    session_id: str | None = None,
    limit: int = 100,
    container: Container = Depends(get_container),
) -> list[dict]:
    return container.tool_call_history.list_recent(session_id=session_id, limit=limit)
