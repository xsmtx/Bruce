"""Windows Job Object confinement for plugin-spawned subprocesses.

This is defense-in-depth against bugs in Bruce's own first-party plugins
(a shell command whose child outlives a timeout, a runaway process tree),
not a boundary against adversarial code — every subprocess-spawning tool
(`terminal_plugin`, `repo_plugin`'s git calls) already requires explicit
human confirmation before it runs. The goal is bounding what a *confirmed*
command can do if it misbehaves, not gating whether it runs at all (that's
`automation/`'s job, unchanged by this module).

`desktop_plugin.py`'s window/clipboard/volume control and `screen_plugin.py`'s
screen capture are deliberately NOT routed through this: they need direct
access to the interactive desktop session (window station, GDI, COM audio,
live clipboard) that a confined subprocess cannot have without losing the
feature entirely. Those stay in-process, relying on their narrow, fixed
API surface instead of a process boundary.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

# win32job Job Object confinement is Windows-only; on other platforms (e.g.
# inside a Linux container) this module still needs to import cleanly so
# terminal_plugin/repo_plugin/system_info_plugin -- which don't themselves
# use anything Windows-specific -- can be imported too. `_job_objects_available`
# starts False there, so the confinement code paths below are simply never
# reached; a subprocess still runs, just relying on the container's own
# process isolation as the confinement boundary instead of a Job Object.
if sys.platform == "win32":
    import win32api
    import win32con
    import win32job
else:
    win32api = win32con = win32job = None  # type: ignore[assignment]

from bruce.core.logging import get_logger

logger = get_logger(__name__)

# Cached verdict; flipped to False on first failure (or never true off-Windows).
_job_objects_available = sys.platform == "win32"


class SandboxTimeoutError(Exception):
    """The command (and its whole process tree) was terminated after exceeding its timeout."""


def _create_confined_job(memory_limit_mb: int, max_process_count: int):
    hJob = win32job.CreateJobObject(None, "")

    info = win32job.QueryInformationJobObject(hJob, win32job.JobObjectExtendedLimitInformation)
    info["BasicLimitInformation"]["LimitFlags"] = (
        win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        | win32job.JOB_OBJECT_LIMIT_ACTIVE_PROCESS
        | win32job.JOB_OBJECT_LIMIT_PROCESS_MEMORY
    )
    info["BasicLimitInformation"]["ActiveProcessLimit"] = max_process_count
    info["ProcessMemoryLimit"] = memory_limit_mb * 1024 * 1024
    win32job.SetInformationJobObject(hJob, win32job.JobObjectExtendedLimitInformation, info)

    ui_flags = (
        win32job.JOB_OBJECT_UILIMIT_HANDLES
        | win32job.JOB_OBJECT_UILIMIT_READCLIPBOARD
        | win32job.JOB_OBJECT_UILIMIT_WRITECLIPBOARD
        | win32job.JOB_OBJECT_UILIMIT_SYSTEMPARAMETERS
        | win32job.JOB_OBJECT_UILIMIT_DISPLAYSETTINGS
        | win32job.JOB_OBJECT_UILIMIT_GLOBALATOMS
        | win32job.JOB_OBJECT_UILIMIT_DESKTOP
        | win32job.JOB_OBJECT_UILIMIT_EXITWINDOWS
    )
    win32job.SetInformationJobObject(
        hJob, win32job.JobObjectBasicUIRestrictions, {"UIRestrictionsClass": ui_flags}
    )
    return hJob


def _attach_to_job(hJob, pid: int):
    access = (
        win32con.PROCESS_SET_QUOTA | win32con.PROCESS_TERMINATE | win32con.PROCESS_QUERY_INFORMATION
    )
    hProcess = win32api.OpenProcess(access, False, pid)
    win32job.AssignProcessToJobObject(hJob, hProcess)
    return hProcess


async def run_sandboxed_subprocess(
    *args: str,
    cwd: str | Path | None = None,
    timeout: float = 60.0,
    max_output_chars: int | None = None,
    memory_limit_mb: int = 1024,
    max_process_count: int = 16,
) -> tuple[int, str, str]:
    """Run `args` as a subprocess, confined to a Windows Job Object when
    available: the whole process tree (not just the direct child) is killed
    on timeout, and the confined tree cannot touch the clipboard, system
    parameters, display settings, or trigger a logoff/shutdown.

    Falls back to an unconfined `asyncio.create_subprocess_exec` if Job
    Object setup fails (e.g. a constrained parent environment) — a command
    a human already confirmed should still run rather than be refused
    because sandbox scaffolding failed. Returns (returncode, stdout, stderr).
    """
    global _job_objects_available

    proc = await asyncio.create_subprocess_exec(
        *args,
        cwd=str(cwd) if cwd is not None else None,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )

    hJob = None
    hProcess = None
    if _job_objects_available:
        try:
            hJob = _create_confined_job(memory_limit_mb, max_process_count)
            hProcess = _attach_to_job(hJob, proc.pid)
        except Exception:
            _job_objects_available = False
            logger.exception("sandbox_job_object_unavailable")
            if hJob is not None:
                win32api.CloseHandle(hJob)
            hJob = None
            hProcess = None

    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except TimeoutError:
        if hJob is not None:
            win32job.TerminateJobObject(hJob, 1)
        else:
            proc.kill()
        # Let asyncio's own Process wrapper observe the exit and finish
        # closing its pipe transport cleanly, rather than leaving that to
        # a later __del__ (which otherwise logs a spurious "unclosed
        # transport" warning once the job kill has already torn things down).
        await proc.wait()
        raise SandboxTimeoutError(f"command timed out after {timeout}s") from None
    finally:
        if hProcess is not None:
            win32api.CloseHandle(hProcess)
        if hJob is not None:
            win32api.CloseHandle(hJob)

    stdout_text = stdout.decode(errors="replace")
    stderr_text = stderr.decode(errors="replace")
    if max_output_chars is not None:
        stdout_text = stdout_text[:max_output_chars]
        stderr_text = stderr_text[:max_output_chars]
    return proc.returncode, stdout_text, stderr_text
