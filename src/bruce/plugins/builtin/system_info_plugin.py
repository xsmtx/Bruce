"""Reports basic system status: CPU, RAM, and (if available) NVIDIA GPU usage."""

from __future__ import annotations

import shutil

import psutil

from bruce.plugins.base import Plugin, ToolSpec
from bruce.plugins.sandbox import run_sandboxed_subprocess


async def _get_system_status() -> str:
    cpu_percent = psutil.cpu_percent(interval=0.3)
    mem = psutil.virtual_memory()
    lines = [
        f"CPU: {cpu_percent:.0f}%",
        f"RAM: {mem.percent:.0f}% used ({mem.used / 1e9:.1f} GB / {mem.total / 1e9:.1f} GB)",
    ]
    gpu_line = await _get_gpu_status()
    if gpu_line:
        lines.append(gpu_line)
    return "\n".join(lines)


async def _get_gpu_status() -> str | None:
    if shutil.which("nvidia-smi") is None:
        return None
    try:
        _, stdout, _ = await run_sandboxed_subprocess(
            "nvidia-smi",
            "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu",
            "--format=csv,noheader,nounits",
            timeout=5,
        )
        name, util, mem_used, mem_total, temp = [p.strip() for p in stdout.strip().split(",")]
        return f"GPU: {name} — {util}% util, {mem_used}/{mem_total} MB VRAM, {temp}C"
    except Exception:
        return None


class SystemInfoPlugin(Plugin):
    name = "system_info"
    description = "Reports current CPU, RAM, and GPU usage."

    def tools(self) -> list[ToolSpec]:
        return [
            ToolSpec(
                name="get_system_status",
                description="Get current CPU, RAM, and GPU utilization.",
                parameters={"type": "object", "properties": {}, "required": []},
                handler=_get_system_status,
            )
        ]
