"""Shell command execution. Always HIGH safety — every command is gated by
the confirmation framework, never just the heuristically-risky-looking ones,
since reliably telling a "safe" shell command from a dangerous one isn't
possible in general.
"""

from __future__ import annotations

from bruce.automation.safety import SafetyLevel
from bruce.plugins.base import Plugin, ToolSpec
from bruce.plugins.sandbox import SandboxTimeoutError, run_sandboxed_subprocess

_TIMEOUT_SECONDS = 60
_OUTPUT_MAX_CHARS = 8000


async def _run_shell_command(command: str, shell: str = "powershell") -> str:
    if shell == "powershell":
        args = ["powershell", "-NoProfile", "-NonInteractive", "-Command", command]
    elif shell == "cmd":
        args = ["cmd", "/c", command]
    elif shell == "wsl":
        args = ["wsl.exe", "bash", "-c", command]
    else:
        return f"Error: unknown shell '{shell}' (expected powershell, cmd, or wsl)"

    try:
        returncode, stdout, stderr = await run_sandboxed_subprocess(*args, timeout=_TIMEOUT_SECONDS)
    except SandboxTimeoutError:
        return f"Error: command timed out after {_TIMEOUT_SECONDS}s"
    except FileNotFoundError:
        return f"Error: '{shell}' is not available on this system"

    output = f"exit code: {returncode}\n"
    if stdout:
        output += f"stdout:\n{stdout}\n"
    if stderr:
        output += f"stderr:\n{stderr}\n"
    if len(output) > _OUTPUT_MAX_CHARS:
        output = output[:_OUTPUT_MAX_CHARS] + "\n... (truncated)"
    return output.strip()


class TerminalPlugin(Plugin):
    name = "terminal"
    description = "Runs shell commands (PowerShell, CMD, or WSL). Always requires confirmation."

    def tools(self) -> list[ToolSpec]:
        return [
            ToolSpec(
                name="run_shell_command",
                description=(
                    "Run a command in a Windows shell and return its output. Always requires "
                    "explicit user confirmation before running, no exceptions."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "command": {"type": "string"},
                        "shell": {
                            "type": "string",
                            "enum": ["powershell", "cmd", "wsl"],
                            "description": "Which shell to run the command in. Defaults to "
                            "powershell.",
                        },
                    },
                    "required": ["command"],
                },
                handler=_run_shell_command,
                safety_level=SafetyLevel.HIGH,
            )
        ]
