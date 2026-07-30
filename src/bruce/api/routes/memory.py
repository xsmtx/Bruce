from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from bruce.api.deps import get_container
from bruce.api.schemas import FactOut
from bruce.core.di import Container

router = APIRouter()


@router.get("/memory/facts", response_model=list[FactOut])
async def list_facts(container: Container = Depends(get_container)) -> list[dict[str, str]]:
    return container.memory_manager.list_facts()


@router.delete("/memory/facts/{fact_id}")
async def delete_fact(
    fact_id: str, container: Container = Depends(get_container)
) -> dict[str, bool]:
    deleted = container.memory_manager.delete_fact(fact_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Fact not found")
    return {"deleted": True}
