"""Screenshot + OCR.

Returns extracted text directly rather than image bytes — Bruce has no
vision-capable LLM wired in yet, so raw image data wouldn't be usable by the
model. `take_screenshot` also saves a PNG and returns its path, for the human
to look at or for Phase 4's Vision agent (real GUI/chart/error-dialog
understanding via a multimodal model) to consume later; this plugin is
intentionally kept separate from desktop_plugin.py so Phase 4 can grow
directly out of it.

Screenshots may capture sensitive on-screen content — same privacy
consideration as any screen-reading capability, not gated differently from
other READ_ONLY tools per how the spec frames screenshots as a normal
capability.
"""

from __future__ import annotations

from datetime import datetime

import mss
import pytesseract
from PIL import Image

from bruce.automation.safety import SafetyLevel
from bruce.core.config import get_settings
from bruce.core.logging import get_logger
from bruce.plugins.base import Plugin, ToolSpec

logger = get_logger(__name__)

_OCR_MAX_CHARS = 20_000


def _configure_tesseract() -> None:
    pytesseract.pytesseract.tesseract_cmd = get_settings().screen.tesseract_path


def _capture_screen(monitor_index: int = 0) -> Image.Image:
    """`monitor_index` 0 = all monitors combined (the default — "what's on my
    screen" shouldn't require knowing which physical monitor matters); use
    `list_windows`-adjacent monitor indices from a future tool if targeting
    a single display ever becomes necessary."""
    with mss.MSS() as sct:
        monitor = sct.monitors[monitor_index]
        shot = sct.grab(monitor)
        return Image.frombytes("RGB", shot.size, shot.rgb)


async def _take_screenshot() -> str:
    settings = get_settings()
    screenshot_dir = settings.resolve_path(settings.screen.screenshot_dir)
    screenshot_dir.mkdir(parents=True, exist_ok=True)

    image = _capture_screen()
    filename = f"{datetime.now():%Y%m%d_%H%M%S}.png"
    path = screenshot_dir / filename
    image.save(path)
    return f"Screenshot saved to {path}"


async def _read_screen_text() -> str:
    _configure_tesseract()
    image = _capture_screen()
    try:
        text = pytesseract.image_to_string(image)
    except Exception as exc:
        logger.exception("ocr_failed")
        return f"Error: OCR failed: {exc}"
    text = text.strip()
    if not text:
        return "(no text detected on screen)"
    if len(text) > _OCR_MAX_CHARS:
        text = text[:_OCR_MAX_CHARS] + f"\n... (truncated, {len(text)} chars total)"
    return text


class ScreenPlugin(Plugin):
    name = "screen"
    description = "Takes screenshots and reads text visible on screen (OCR)."

    def tools(self) -> list[ToolSpec]:
        no_args = {"type": "object", "properties": {}, "required": []}
        return [
            ToolSpec(
                "take_screenshot",
                "Capture the screen and save it as an image file.",
                no_args,
                _take_screenshot,
                safety_level=SafetyLevel.READ_ONLY,
            ),
            ToolSpec(
                "read_screen_text",
                "Capture the screen and extract any visible text (OCR).",
                no_args,
                _read_screen_text,
                safety_level=SafetyLevel.READ_ONLY,
            ),
        ]
