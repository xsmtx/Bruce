"""Desktop control: windows, volume, brightness, clipboard, notifications,
launching applications.

Window targeting accepts either a numeric `hwnd` (from `list_windows`) or a
case-insensitive title substring — the model rarely knows a raw window
handle up front. `close_window` is the only tool here above `LOW`: it could
lose unsaved work, so it goes through the same confirmation gate as
`delete_file` (see automation/pending_actions.py) — no new gating logic
needed, just the right `safety_level`.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import screen_brightness_control as sbc
import win32clipboard
import win32con
import win32gui
from pycaw.pycaw import AudioUtilities
from winotify import Notification

from bruce.automation.safety import SafetyLevel
from bruce.plugins.base import Plugin, ToolSpec


def _list_visible_windows() -> list[tuple[int, str]]:
    results: list[tuple[int, str]] = []

    def _callback(hwnd: int, _: object) -> bool:
        if win32gui.IsWindowVisible(hwnd) and win32gui.GetWindowText(hwnd):
            results.append((hwnd, win32gui.GetWindowText(hwnd)))
        return True

    win32gui.EnumWindows(_callback, None)
    return results


def _resolve_window(target: str) -> int | None:
    if target.isdigit():
        hwnd = int(target)
        return hwnd if win32gui.IsWindow(hwnd) else None
    target_lower = target.lower()
    for hwnd, title in _list_visible_windows():
        if target_lower in title.lower():
            return hwnd
    return None


def _volume_interface():
    return AudioUtilities.GetSpeakers().EndpointVolume


# --- windows ---


async def _list_windows() -> str:
    windows = _list_visible_windows()
    if not windows:
        return "(no visible windows)"
    return "\n".join(f"{hwnd}\t{title}" for hwnd, title in windows)


async def _get_active_window() -> str:
    hwnd = win32gui.GetForegroundWindow()
    title = win32gui.GetWindowText(hwnd)
    return f"{hwnd}\t{title}" if title else "(no active window)"


async def _focus_window(window: str) -> str:
    hwnd = _resolve_window(window)
    if hwnd is None:
        return f"Error: no window matching '{window}'"
    win32gui.SetForegroundWindow(hwnd)
    return f"Focused window: {win32gui.GetWindowText(hwnd)}"


async def _move_window(window: str, x: int, y: int) -> str:
    hwnd = _resolve_window(window)
    if hwnd is None:
        return f"Error: no window matching '{window}'"
    left, top, right, bottom = win32gui.GetWindowRect(hwnd)
    win32gui.MoveWindow(hwnd, x, y, right - left, bottom - top, True)
    return f"Moved window '{win32gui.GetWindowText(hwnd)}' to ({x}, {y})"


async def _resize_window(window: str, width: int, height: int) -> str:
    hwnd = _resolve_window(window)
    if hwnd is None:
        return f"Error: no window matching '{window}'"
    left, top, _, _ = win32gui.GetWindowRect(hwnd)
    win32gui.MoveWindow(hwnd, left, top, width, height, True)
    return f"Resized window '{win32gui.GetWindowText(hwnd)}' to {width}x{height}"


async def _minimize_window(window: str) -> str:
    hwnd = _resolve_window(window)
    if hwnd is None:
        return f"Error: no window matching '{window}'"
    win32gui.ShowWindow(hwnd, win32con.SW_MINIMIZE)
    return f"Minimized window: {win32gui.GetWindowText(hwnd)}"


async def _maximize_window(window: str) -> str:
    hwnd = _resolve_window(window)
    if hwnd is None:
        return f"Error: no window matching '{window}'"
    win32gui.ShowWindow(hwnd, win32con.SW_MAXIMIZE)
    return f"Maximized window: {win32gui.GetWindowText(hwnd)}"


async def _restore_window(window: str) -> str:
    hwnd = _resolve_window(window)
    if hwnd is None:
        return f"Error: no window matching '{window}'"
    win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
    return f"Restored window: {win32gui.GetWindowText(hwnd)}"


async def _close_window(window: str) -> str:
    hwnd = _resolve_window(window)
    if hwnd is None:
        return f"Error: no window matching '{window}'"
    title = win32gui.GetWindowText(hwnd)
    win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
    return f"Closed window: {title}"


# --- volume ---


async def _get_volume() -> str:
    return f"{round(_volume_interface().GetMasterVolumeLevelScalar() * 100)}%"


async def _is_muted() -> str:
    return "muted" if _volume_interface().GetMute() else "not muted"


async def _set_volume(level: int) -> str:
    level = max(0, min(100, level))
    _volume_interface().SetMasterVolumeLevelScalar(level / 100, None)
    return f"Volume set to {level}%"


async def _mute() -> str:
    _volume_interface().SetMute(1, None)
    return "Muted"


async def _unmute() -> str:
    _volume_interface().SetMute(0, None)
    return "Unmuted"


# --- brightness ---


async def _get_brightness() -> str:
    try:
        levels = sbc.get_brightness()
    except Exception as exc:
        return f"Error: could not read brightness: {exc}"
    readable = [v for v in levels if v is not None]
    return ", ".join(f"{v}%" for v in readable) if readable else "(no readable displays)"


async def _set_brightness(level: int) -> str:
    level = max(0, min(100, level))
    try:
        sbc.set_brightness(level)
    except Exception as exc:
        return f"Error: could not set brightness: {exc}"
    return f"Brightness set to {level}%"


# --- clipboard ---


async def _get_clipboard() -> str:
    win32clipboard.OpenClipboard()
    try:
        return win32clipboard.GetClipboardData(win32clipboard.CF_UNICODETEXT)
    except TypeError:
        return "(clipboard is empty or contains non-text data)"
    finally:
        win32clipboard.CloseClipboard()


async def _set_clipboard(text: str) -> str:
    win32clipboard.OpenClipboard()
    try:
        win32clipboard.EmptyClipboard()
        win32clipboard.SetClipboardData(win32clipboard.CF_UNICODETEXT, text)
    finally:
        win32clipboard.CloseClipboard()
    return "Clipboard updated"


# --- notifications & launching ---


async def _show_notification(title: str, message: str = "") -> str:
    Notification(app_id="Bruce", title=title, msg=message).show()
    return f"Notification shown: {title}"


async def _launch_application(name_or_path: str) -> str:
    path = Path(name_or_path).expanduser()
    try:
        if path.exists():
            os.startfile(str(path))
        else:
            subprocess.Popen(name_or_path, shell=True)
        return f"Launched: {name_or_path}"
    except OSError as exc:
        return f"Error: could not launch '{name_or_path}': {exc}"


class DesktopPlugin(Plugin):
    name = "desktop"
    description = (
        "Controls windows, volume, brightness, clipboard, notifications, and launches apps."
    )

    def tools(self) -> list[ToolSpec]:
        no_args = {"type": "object", "properties": {}, "required": []}
        window_arg = {
            "type": "object",
            "properties": {
                "window": {
                    "type": "string",
                    "description": "A window title substring, or an hwnd from list_windows.",
                }
            },
            "required": ["window"],
        }
        return [
            ToolSpec("list_windows", "List all visible windows.", no_args, _list_windows,
                     safety_level=SafetyLevel.READ_ONLY),
            ToolSpec("get_active_window", "Get the currently focused window.", no_args,
                     _get_active_window, safety_level=SafetyLevel.READ_ONLY),
            ToolSpec("focus_window", "Bring a window to the foreground.", window_arg,
                     _focus_window, safety_level=SafetyLevel.LOW),
            ToolSpec(
                "move_window",
                "Move a window to a screen position.",
                {
                    "type": "object",
                    "properties": {
                        "window": window_arg["properties"]["window"],
                        "x": {"type": "integer"},
                        "y": {"type": "integer"},
                    },
                    "required": ["window", "x", "y"],
                },
                _move_window,
                safety_level=SafetyLevel.LOW,
            ),
            ToolSpec(
                "resize_window",
                "Resize a window.",
                {
                    "type": "object",
                    "properties": {
                        "window": window_arg["properties"]["window"],
                        "width": {"type": "integer"},
                        "height": {"type": "integer"},
                    },
                    "required": ["window", "width", "height"],
                },
                _resize_window,
                safety_level=SafetyLevel.LOW,
            ),
            ToolSpec("minimize_window", "Minimize a window.", window_arg, _minimize_window,
                     safety_level=SafetyLevel.LOW),
            ToolSpec("maximize_window", "Maximize a window.", window_arg, _maximize_window,
                     safety_level=SafetyLevel.LOW),
            ToolSpec("restore_window", "Restore a minimized/maximized window.", window_arg,
                     _restore_window, safety_level=SafetyLevel.LOW),
            ToolSpec(
                "close_window",
                "Close a window. May lose unsaved work in that application.",
                window_arg,
                _close_window,
                safety_level=SafetyLevel.MEDIUM,
            ),
            ToolSpec("get_volume", "Get the current system volume (0-100%).", no_args,
                     _get_volume, safety_level=SafetyLevel.READ_ONLY),
            ToolSpec("is_muted", "Check whether system audio is muted.", no_args, _is_muted,
                     safety_level=SafetyLevel.READ_ONLY),
            ToolSpec(
                "set_volume",
                "Set the system volume.",
                {
                    "type": "object",
                    "properties": {"level": {"type": "integer", "description": "0-100"}},
                    "required": ["level"],
                },
                _set_volume,
                safety_level=SafetyLevel.LOW,
            ),
            ToolSpec("mute", "Mute system audio.", no_args, _mute, safety_level=SafetyLevel.LOW),
            ToolSpec("unmute", "Unmute system audio.", no_args, _unmute,
                     safety_level=SafetyLevel.LOW),
            ToolSpec("get_brightness", "Get current monitor brightness levels.", no_args,
                     _get_brightness, safety_level=SafetyLevel.READ_ONLY),
            ToolSpec(
                "set_brightness",
                "Set monitor brightness for all connected displays.",
                {
                    "type": "object",
                    "properties": {"level": {"type": "integer", "description": "0-100"}},
                    "required": ["level"],
                },
                _set_brightness,
                safety_level=SafetyLevel.LOW,
            ),
            ToolSpec("get_clipboard", "Get the current clipboard text.", no_args,
                     _get_clipboard, safety_level=SafetyLevel.READ_ONLY),
            ToolSpec(
                "set_clipboard",
                "Set the clipboard text.",
                {
                    "type": "object",
                    "properties": {"text": {"type": "string"}},
                    "required": ["text"],
                },
                _set_clipboard,
                safety_level=SafetyLevel.LOW,
            ),
            ToolSpec(
                "show_notification",
                "Show a Windows toast notification.",
                {
                    "type": "object",
                    "properties": {
                        "title": {"type": "string"},
                        "message": {"type": "string"},
                    },
                    "required": ["title"],
                },
                _show_notification,
                safety_level=SafetyLevel.LOW,
            ),
            ToolSpec(
                "launch_application",
                "Launch an application by name (if on PATH) or full file path.",
                {
                    "type": "object",
                    "properties": {"name_or_path": {"type": "string"}},
                    "required": ["name_or_path"],
                },
                _launch_application,
                safety_level=SafetyLevel.LOW,
            ),
        ]
