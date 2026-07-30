"""Exercises real subprocesses and real Windows Job Objects (unavoidable —
it's what this module does), same convention as test_terminal_plugin.py.
"""

from __future__ import annotations

import sys
import uuid

import psutil
import pytest

from bruce.plugins import sandbox
from bruce.plugins.sandbox import SandboxTimeoutError, run_sandboxed_subprocess


async def test_captures_stdout_and_returncode():
    returncode, stdout, _stderr = await run_sandboxed_subprocess("cmd", "/c", "echo hello")
    assert returncode == 0
    assert "hello" in stdout


async def test_nonzero_exit_code_is_reported():
    returncode, _stdout, _stderr = await run_sandboxed_subprocess("cmd", "/c", "exit 1")
    assert returncode == 1


async def test_timeout_raises_sandbox_timeout_error():
    with pytest.raises(SandboxTimeoutError):
        await run_sandboxed_subprocess("cmd", "/c", "ping -n 30 127.0.0.1", timeout=1)


async def test_whole_process_tree_killed_on_timeout(tmp_path):
    # cmd.exe's own command-line reparsing makes nested-quoted "start /b"
    # invocations fragile to construct reliably, so the parent is a tiny
    # launcher script (spawned directly, no shell) that spawns its own
    # grandchild via subprocess.Popen and then sleeps — this keeps both
    # levels of process creation in Python's list-based argv handling
    # instead of a hand-built command-line string. The marker path is
    # passed as a plain argv value (not embedded in generated source text)
    # to avoid Windows-path-backslash string-escaping traps entirely.
    marker = tmp_path / f"sandbox_test_{uuid.uuid4().hex}.marker"
    grandchild = tmp_path / "grandchild.py"
    grandchild.write_text(
        "import pathlib, sys, time\npathlib.Path(sys.argv[1]).write_text('up')\ntime.sleep(30)\n"
    )
    launcher = tmp_path / "launcher.py"
    launcher.write_text(
        "import subprocess, sys, time\n"
        f"subprocess.Popen([sys.executable, {str(grandchild)!r}, {str(marker)!r}])\n"
        "time.sleep(30)\n"
    )

    with pytest.raises(SandboxTimeoutError):
        await run_sandboxed_subprocess(sys.executable, str(launcher), timeout=2)

    # Confirm the grandchild actually started (proves this test would have
    # been meaningful) then confirm it no longer exists.
    for _ in range(50):
        if marker.exists():
            break
        await _sleep(0.1)
    assert marker.exists(), "grandchild never started — test setup is broken"

    for _ in range(50):
        survivors = [
            p
            for p in psutil.process_iter(["cmdline"])
            if p.info["cmdline"] and str(marker) in " ".join(p.info["cmdline"])
        ]
        if not survivors:
            break
        await _sleep(0.1)
    else:
        pytest.fail(f"grandchild process survived job termination: {survivors}")


async def _sleep(seconds: float) -> None:
    import asyncio

    await asyncio.sleep(seconds)


async def test_max_output_chars_truncates_each_stream():
    returncode, stdout, _stderr = await run_sandboxed_subprocess(
        "cmd", "/c", "echo " + "x" * 100, max_output_chars=10
    )
    assert returncode == 0
    assert len(stdout) <= 10


async def test_sandbox_scaffolding_failure_falls_back(monkeypatch):
    def _boom(*args, **kwargs):
        raise RuntimeError("simulated job object failure")

    monkeypatch.setattr(sandbox, "_job_objects_available", True)
    monkeypatch.setattr(sandbox, "_create_confined_job", _boom)

    returncode, stdout, _stderr = await run_sandboxed_subprocess("cmd", "/c", "echo hello")
    assert returncode == 0
    assert "hello" in stdout
