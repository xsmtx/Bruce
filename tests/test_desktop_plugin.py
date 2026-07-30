"""Safety levels are asserted for every tool. Read-only queries run for real
(safe — nothing changes). Anything that would move a window, change system
volume, or overwrite the clipboard during a test run is mocked at the
underlying win32/pycaw/screen_brightness_control call, per the plan's own
rule: tests should never make visible changes to the developer's machine."""

from __future__ import annotations

from unittest.mock import MagicMock

from bruce.automation.safety import SafetyLevel
from bruce.plugins.builtin import desktop_plugin
from bruce.plugins.builtin.desktop_plugin import DesktopPlugin

_EXPECTED_SAFETY = {
    "list_windows": SafetyLevel.READ_ONLY,
    "get_active_window": SafetyLevel.READ_ONLY,
    "focus_window": SafetyLevel.LOW,
    "move_window": SafetyLevel.LOW,
    "resize_window": SafetyLevel.LOW,
    "minimize_window": SafetyLevel.LOW,
    "maximize_window": SafetyLevel.LOW,
    "restore_window": SafetyLevel.LOW,
    "close_window": SafetyLevel.MEDIUM,
    "get_volume": SafetyLevel.READ_ONLY,
    "is_muted": SafetyLevel.READ_ONLY,
    "set_volume": SafetyLevel.LOW,
    "mute": SafetyLevel.LOW,
    "unmute": SafetyLevel.LOW,
    "get_brightness": SafetyLevel.READ_ONLY,
    "set_brightness": SafetyLevel.LOW,
    "get_clipboard": SafetyLevel.READ_ONLY,
    "set_clipboard": SafetyLevel.LOW,
    "show_notification": SafetyLevel.LOW,
    "launch_application": SafetyLevel.LOW,
}


def _tool(name: str):
    tools = {t.name: t for t in DesktopPlugin().tools()}
    return tools[name]


def test_all_tools_have_expected_safety_levels():
    tools = {t.name: t for t in DesktopPlugin().tools()}
    assert set(tools) == set(_EXPECTED_SAFETY)
    for name, expected in _EXPECTED_SAFETY.items():
        assert tools[name].safety_level == expected, name


# --- real, read-only calls: safe, no visible side effects ---


async def test_list_windows_returns_real_windows():
    result = await _tool("list_windows").handler()
    assert result != "(no visible windows)"
    assert "\t" in result


async def test_get_active_window_returns_something():
    result = await _tool("get_active_window").handler()
    assert result


async def test_get_volume_returns_a_percentage():
    assert (await _tool("get_volume").handler()).endswith("%")


async def test_is_muted_returns_a_known_state():
    assert await _tool("is_muted").handler() in {"muted", "not muted"}


async def test_get_brightness_does_not_raise():
    assert isinstance(await _tool("get_brightness").handler(), str)


async def test_get_clipboard_does_not_raise():
    assert isinstance(await _tool("get_clipboard").handler(), str)


# --- _resolve_window: pure matching logic ---


def test_resolve_window_matches_title_substring(monkeypatch):
    monkeypatch.setattr(
        desktop_plugin,
        "_list_visible_windows",
        lambda: [(111, "Notepad - untitled"), (222, "Bruce - Google Chrome")],
    )
    assert desktop_plugin._resolve_window("chrome") == 222
    assert desktop_plugin._resolve_window("NOTEPAD") == 111
    assert desktop_plugin._resolve_window("does-not-exist") is None


def test_resolve_window_by_real_hwnd():
    windows = desktop_plugin._list_visible_windows()
    assert windows
    hwnd, _ = windows[0]
    assert desktop_plugin._resolve_window(str(hwnd)) == hwnd


def test_resolve_window_rejects_unknown_hwnd():
    assert desktop_plugin._resolve_window("999999999") is None


# --- mutating operations: mocked, never touch the real machine ---


async def test_move_window_calls_win32_with_current_size(monkeypatch):
    monkeypatch.setattr(desktop_plugin, "_resolve_window", lambda w: 555)
    monkeypatch.setattr(desktop_plugin.win32gui, "GetWindowRect", lambda hwnd: (10, 20, 110, 220))
    monkeypatch.setattr(desktop_plugin.win32gui, "GetWindowText", lambda hwnd: "Fake Window")
    move_calls = []
    monkeypatch.setattr(
        desktop_plugin.win32gui, "MoveWindow", lambda *args: move_calls.append(args)
    )

    result = await _tool("move_window").handler(window="fake", x=50, y=60)

    assert move_calls == [(555, 50, 60, 100, 200, True)]
    assert "Moved window" in result


async def test_close_window_posts_wm_close(monkeypatch):
    monkeypatch.setattr(desktop_plugin, "_resolve_window", lambda w: 555)
    monkeypatch.setattr(desktop_plugin.win32gui, "GetWindowText", lambda hwnd: "Fake Window")
    post_calls = []
    monkeypatch.setattr(
        desktop_plugin.win32gui, "PostMessage", lambda *args: post_calls.append(args)
    )

    result = await _tool("close_window").handler(window="fake")

    assert post_calls == [(555, desktop_plugin.win32con.WM_CLOSE, 0, 0)]
    assert "Closed window" in result


async def test_window_action_on_unknown_window_returns_error(monkeypatch):
    monkeypatch.setattr(desktop_plugin, "_resolve_window", lambda w: None)
    result = await _tool("focus_window").handler(window="nope")
    assert result.startswith("Error:")


async def test_set_volume_clamps_and_scales(monkeypatch):
    fake_vol = MagicMock()
    monkeypatch.setattr(desktop_plugin, "_volume_interface", lambda: fake_vol)

    await _tool("set_volume").handler(level=150)  # clamps to 100

    fake_vol.SetMasterVolumeLevelScalar.assert_called_once_with(1.0, None)


async def test_mute_and_unmute(monkeypatch):
    fake_vol = MagicMock()
    monkeypatch.setattr(desktop_plugin, "_volume_interface", lambda: fake_vol)

    await _tool("mute").handler()
    fake_vol.SetMute.assert_called_with(1, None)

    await _tool("unmute").handler()
    fake_vol.SetMute.assert_called_with(0, None)


async def test_set_brightness_clamps(monkeypatch):
    calls = []
    monkeypatch.setattr(desktop_plugin.sbc, "set_brightness", lambda level: calls.append(level))

    await _tool("set_brightness").handler(level=-10)

    assert calls == [0]


async def test_set_clipboard_writes_without_touching_the_real_clipboard(monkeypatch):
    calls = {}
    monkeypatch.setattr(desktop_plugin.win32clipboard, "OpenClipboard", lambda: None)
    monkeypatch.setattr(desktop_plugin.win32clipboard, "CloseClipboard", lambda: None)
    monkeypatch.setattr(desktop_plugin.win32clipboard, "EmptyClipboard", lambda: None)
    monkeypatch.setattr(
        desktop_plugin.win32clipboard,
        "SetClipboardData",
        lambda fmt, text: calls.setdefault("text", text),
    )

    result = await _tool("set_clipboard").handler(text="hello")

    assert calls["text"] == "hello"
    assert result == "Clipboard updated"


async def test_launch_application_uses_startfile_for_an_existing_path(monkeypatch, tmp_path):
    target = tmp_path / "app.exe"
    target.write_text("")
    calls = []
    monkeypatch.setattr(desktop_plugin.os, "startfile", lambda p: calls.append(p))

    result = await _tool("launch_application").handler(name_or_path=str(target))

    assert calls == [str(target)]
    assert "Launched" in result


async def test_launch_application_falls_back_to_subprocess_for_a_bare_command(monkeypatch):
    calls = []
    monkeypatch.setattr(
        desktop_plugin.subprocess, "Popen", lambda cmd, shell: calls.append((cmd, shell))
    )

    result = await _tool("launch_application").handler(name_or_path="notepad")

    assert calls == [("notepad", True)]
    assert "Launched" in result


async def test_show_notification_calls_winotify(monkeypatch):
    shown = []

    class FakeNotification:
        def __init__(self, app_id, title, msg):
            shown.append((app_id, title, msg))

        def show(self):
            pass

    monkeypatch.setattr(desktop_plugin, "Notification", FakeNotification)

    result = await _tool("show_notification").handler(title="Hi", message="there")

    assert shown == [("Bruce", "Hi", "there")]
    assert "Notification shown" in result
