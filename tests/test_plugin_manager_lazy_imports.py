"""plugins/manager.py's lazy plugin-module imports (see manager.py's
_BUILTIN_REGISTRY docstring): loading a plugin set that excludes
desktop/screen/terminal must never import their modules -- or the Windows-only
packages they import at their own top level (pycaw, winotify, win32gui) --
which is exactly the invariant a headless/Linux deployment depends on.

Runs in a subprocess for a genuinely clean sys.modules, since other tests in
the same suite run may have already imported desktop_plugin."""

from __future__ import annotations

import subprocess
import sys

_CHECK_SCRIPT = """
import asyncio
from bruce.plugins.manager import PluginManager

async def main():
    manager = PluginManager(enabled=["datetime", "system_info", "file_ops"])
    await manager.load_enabled()

asyncio.run(main())

import sys
assert "bruce.plugins.builtin.desktop_plugin" not in sys.modules
assert "bruce.plugins.builtin.screen_plugin" not in sys.modules
assert "bruce.plugins.builtin.terminal_plugin" not in sys.modules
print("OK")
"""


def test_disabled_plugins_are_never_imported():
    result = subprocess.run(
        [sys.executable, "-c", _CHECK_SCRIPT],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "OK" in result.stdout
