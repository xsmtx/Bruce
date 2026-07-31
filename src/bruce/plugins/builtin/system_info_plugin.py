"""Reports basic system status: CPU, RAM, and (if available) NVIDIA GPU usage."""

from __future__ import annotations

import shutil

import psutil

from bruce.plugins.base import Plugin, ToolSpec
from bruce.plugins.sandbox import run_sandboxed_subprocess


async def collect_cpu_ram(interval: float | None = None) -> dict[str, float]:
    """`interval=0.3` blocks briefly for an accurate one-shot reading (fine
    for a rare LLM tool call); `interval=None` is non-blocking and returns
    the delta since the last call (the right mode for a value sampled
    repeatedly, e.g. by a polled HTTP route -- the first sample after
    process start reads 0.0, which is expected `psutil` behavior, not a
    bug worth working around).
    """
    cpu_percent = psutil.cpu_percent(interval=interval)
    mem = psutil.virtual_memory()
    return {
        "cpu_percent": cpu_percent,
        "mem_percent": mem.percent,
        "mem_used_gb": mem.used / 1e9,
        "mem_total_gb": mem.total / 1e9,
    }


async def collect_gpu() -> dict[str, float | str] | None:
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
        return {
            "gpu_name": name,
            "gpu_util_percent": float(util),
            "gpu_mem_used_mb": float(mem_used),
            "gpu_mem_total_mb": float(mem_total),
            "gpu_temp_c": float(temp),
        }
    except Exception:
        return None


async def _get_system_status() -> str:
    cpu_ram = await collect_cpu_ram(interval=0.3)
    lines = [
        f"CPU: {cpu_ram['cpu_percent']:.0f}%",
        f"RAM: {cpu_ram['mem_percent']:.0f}% used "
        f"({cpu_ram['mem_used_gb']:.1f} GB / {cpu_ram['mem_total_gb']:.1f} GB)",
    ]
    gpu = await collect_gpu()
    if gpu:
        lines.append(
            f"GPU: {gpu['gpu_name']} — {gpu['gpu_util_percent']:.0f}% util, "
            f"{gpu['gpu_mem_used_mb']:.0f}/{gpu['gpu_mem_total_mb']:.0f} MB VRAM, "
            f"{gpu['gpu_temp_c']:.0f}C"
        )
    return "\n".join(lines)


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
