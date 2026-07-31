"""system_info_plugin tests mock only the actual boundary (psutil, the
nvidia-smi subprocess) and let the real parsing/formatting logic run,
matching tests/test_web_plugin.py's approach."""

from __future__ import annotations

from bruce.plugins.builtin import system_info_plugin


class _FakeVirtualMemory:
    def __init__(self, percent: float, used: float, total: float) -> None:
        self.percent = percent
        self.used = used
        self.total = total


async def test_collect_cpu_ram_blocking_interval(monkeypatch):
    calls = []
    monkeypatch.setattr(
        system_info_plugin.psutil,
        "cpu_percent",
        lambda interval=None: calls.append(interval) or 42.0,
    )
    monkeypatch.setattr(
        system_info_plugin.psutil,
        "virtual_memory",
        lambda: _FakeVirtualMemory(percent=55.0, used=4e9, total=8e9),
    )

    result = await system_info_plugin.collect_cpu_ram(interval=0.3)

    assert calls == [0.3]
    assert result == {
        "cpu_percent": 42.0,
        "mem_percent": 55.0,
        "mem_used_gb": 4.0,
        "mem_total_gb": 8.0,
    }


async def test_collect_cpu_ram_non_blocking_interval(monkeypatch):
    calls = []
    monkeypatch.setattr(
        system_info_plugin.psutil,
        "cpu_percent",
        lambda interval=None: calls.append(interval) or 10.0,
    )
    monkeypatch.setattr(
        system_info_plugin.psutil,
        "virtual_memory",
        lambda: _FakeVirtualMemory(percent=20.0, used=1e9, total=2e9),
    )

    result = await system_info_plugin.collect_cpu_ram(interval=None)

    assert calls == [None]
    assert result["cpu_percent"] == 10.0


async def test_collect_gpu_returns_none_without_nvidia_smi(monkeypatch):
    monkeypatch.setattr(system_info_plugin.shutil, "which", lambda name: None)

    result = await system_info_plugin.collect_gpu()

    assert result is None


async def test_collect_gpu_parses_csv_output(monkeypatch):
    monkeypatch.setattr(system_info_plugin.shutil, "which", lambda name: "/usr/bin/nvidia-smi")

    async def fake_run_sandboxed_subprocess(*args, **kwargs):
        return (0, "NVIDIA GeForce RTX 5070, 71, 6000, 12000, 61\n", "")

    monkeypatch.setattr(
        system_info_plugin, "run_sandboxed_subprocess", fake_run_sandboxed_subprocess
    )

    result = await system_info_plugin.collect_gpu()

    assert result == {
        "gpu_name": "NVIDIA GeForce RTX 5070",
        "gpu_util_percent": 71.0,
        "gpu_mem_used_mb": 6000.0,
        "gpu_mem_total_mb": 12000.0,
        "gpu_temp_c": 61.0,
    }


async def test_collect_gpu_returns_none_on_subprocess_failure(monkeypatch):
    monkeypatch.setattr(system_info_plugin.shutil, "which", lambda name: "/usr/bin/nvidia-smi")

    async def failing_run_sandboxed_subprocess(*args, **kwargs):
        raise RuntimeError("nvidia-smi not responding")

    monkeypatch.setattr(
        system_info_plugin, "run_sandboxed_subprocess", failing_run_sandboxed_subprocess
    )

    result = await system_info_plugin.collect_gpu()

    assert result is None


async def test_get_system_status_string_includes_cpu_ram_and_gpu(monkeypatch):
    monkeypatch.setattr(system_info_plugin.psutil, "cpu_percent", lambda interval=None: 42.0)
    monkeypatch.setattr(
        system_info_plugin.psutil,
        "virtual_memory",
        lambda: _FakeVirtualMemory(percent=55.0, used=4e9, total=8e9),
    )
    monkeypatch.setattr(system_info_plugin.shutil, "which", lambda name: "/usr/bin/nvidia-smi")

    async def fake_run_sandboxed_subprocess(*args, **kwargs):
        return (0, "NVIDIA GeForce RTX 5070, 71, 6000, 12000, 61\n", "")

    monkeypatch.setattr(
        system_info_plugin, "run_sandboxed_subprocess", fake_run_sandboxed_subprocess
    )

    status = await system_info_plugin._get_system_status()

    assert "CPU: 42%" in status
    assert "RAM: 55% used (4.0 GB / 8.0 GB)" in status
    assert "GPU: NVIDIA GeForce RTX 5070 — 71% util, 6000/12000 MB VRAM, 61C" in status


async def test_get_system_status_omits_gpu_line_when_absent(monkeypatch):
    monkeypatch.setattr(system_info_plugin.psutil, "cpu_percent", lambda interval=None: 10.0)
    monkeypatch.setattr(
        system_info_plugin.psutil,
        "virtual_memory",
        lambda: _FakeVirtualMemory(percent=20.0, used=1e9, total=2e9),
    )
    monkeypatch.setattr(system_info_plugin.shutil, "which", lambda name: None)

    status = await system_info_plugin._get_system_status()

    assert "GPU" not in status


def test_plugin_exposes_get_system_status_tool():
    plugin = system_info_plugin.SystemInfoPlugin()
    tools = plugin.tools()
    assert len(tools) == 1
    assert tools[0].name == "get_system_status"
