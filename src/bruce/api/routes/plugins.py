from __future__ import annotations

from fastapi import APIRouter, Depends

from bruce.api.deps import get_container
from bruce.api.schemas import PluginOut
from bruce.core.di import Container

router = APIRouter()


@router.get("/plugins", response_model=list[PluginOut])
async def list_plugins(container: Container = Depends(get_container)) -> list[dict[str, str]]:
    return container.plugin_manager.list_plugins()
