"""Exercises the real OS shell (unavoidable — it's what this tool does), but
stays fast and side-effect-free. Confirmation gating itself is tested in
test_conversation_confirmation.py; these tests call the plugin directly,
same as test_file_ops_plugin.py."""

from __future__ import annotations

from bruce.automation.safety import SafetyLevel
from bruce.plugins.builtin.terminal_plugin import TerminalPlugin


def _tool():
    return TerminalPlugin().tools()[0]


def test_safety_level_is_always_high():
    assert _tool().safety_level == SafetyLevel.HIGH


async def test_run_powershell_command_captures_output():
    result = await _tool().handler(command="Write-Output hello", shell="powershell")
    assert "exit code: 0" in result
    assert "hello" in result


async def test_run_cmd_command_captures_output():
    result = await _tool().handler(command="echo hello", shell="cmd")
    assert "exit code: 0" in result
    assert "hello" in result


async def test_nonzero_exit_code_is_reported():
    result = await _tool().handler(command="exit 1", shell="powershell")
    assert "exit code: 1" in result


async def test_unknown_shell_returns_error_not_exception():
    result = await _tool().handler(command="echo hi", shell="fish")
    assert result.startswith("Error:")
