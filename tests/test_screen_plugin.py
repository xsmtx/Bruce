"""Screenshot + OCR run for real against tmp_path — screenshotting your own
screen is read-only/safe, unlike desktop_plugin's volume/window mutations,
so there's no need to mock the underlying mss/pytesseract calls. This is the
one place a test genuinely exercises the full capture+OCR pipeline, matching
how test_terminal_plugin.py hits the real shell."""

from __future__ import annotations

from pathlib import Path

from bruce.automation.safety import SafetyLevel
from bruce.plugins.builtin import screen_plugin
from bruce.plugins.builtin.screen_plugin import ScreenPlugin


class _FakeScreenSettings:
    def __init__(self, screenshot_dir: str, tesseract_path: str) -> None:
        self.screenshot_dir = screenshot_dir
        self.tesseract_path = tesseract_path


class _FakeSettings:
    def __init__(self, screenshot_dir: str, tesseract_path: str) -> None:
        self.screen = _FakeScreenSettings(screenshot_dir, tesseract_path)

    def resolve_path(self, relative: str) -> Path:
        return Path(relative)


def _tool(name: str):
    tools = {t.name: t for t in ScreenPlugin().tools()}
    return tools[name]


def _patch_settings(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(
        screen_plugin,
        "get_settings",
        lambda: _FakeSettings(str(tmp_path), r"C:\Program Files\Tesseract-OCR\tesseract.exe"),
    )


def test_tools_have_expected_safety_levels():
    tools = {t.name: t for t in ScreenPlugin().tools()}
    assert set(tools) == {"take_screenshot", "read_screen_text"}
    assert tools["take_screenshot"].safety_level == SafetyLevel.READ_ONLY
    assert tools["read_screen_text"].safety_level == SafetyLevel.READ_ONLY


async def test_take_screenshot_saves_a_real_png(monkeypatch, tmp_path):
    _patch_settings(monkeypatch, tmp_path)

    result = await _tool("take_screenshot").handler()

    assert "Screenshot saved to" in result
    saved = list(tmp_path.glob("*.png"))
    assert len(saved) == 1
    assert saved[0].stat().st_size > 0


async def test_read_screen_text_extracts_real_text(monkeypatch, tmp_path):
    _patch_settings(monkeypatch, tmp_path)

    result = await _tool("read_screen_text").handler()

    assert isinstance(result, str)
    assert result != ""
