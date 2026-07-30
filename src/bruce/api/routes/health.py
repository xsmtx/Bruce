from __future__ import annotations

from fastapi import APIRouter, Depends

from bruce.api.deps import get_container
from bruce.api.schemas import HealthOut
from bruce.core.di import Container

router = APIRouter()


@router.get("/health", response_model=HealthOut)
async def health(container: Container = Depends(get_container)) -> HealthOut:
    return HealthOut(
        status="ok",
        llm_provider=container.settings.llm.provider,
        llm_model=container.settings.llm.model,
    )
