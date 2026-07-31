from __future__ import annotations

from fastapi import APIRouter, Depends

from bruce.api.deps import get_container
from bruce.api.schemas import SystemStatusOut
from bruce.core.di import Container
from bruce.plugins.builtin.system_info_plugin import collect_cpu_ram, collect_gpu

router = APIRouter()


@router.get("/system/status", response_model=SystemStatusOut)
async def get_system_status(container: Container = Depends(get_container)) -> SystemStatusOut:
    if container.plugin_manager.find_tool("get_system_status") is None:
        return SystemStatusOut(available=False)

    cpu_ram = await collect_cpu_ram(interval=None)
    gpu = await collect_gpu()
    return SystemStatusOut(available=True, **cpu_ram, **(gpu or {}))
