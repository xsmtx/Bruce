"""VisionLoop: a periodic, budget-aware background screen watcher.

Every `capture_interval_seconds`, grab a screenshot; skip everything else if
the screen hasn't meaningfully changed since the last tick. If it has,
run OCR (`pytesseract`, the same dependency `screen_plugin.py` already
uses) and check for error-indicator keywords — a cheap, deterministic gate
that's the actual "budget-aware" mechanism, not just the interval.

**Why OCR-gated rather than asking the vision model to judge "is there a
problem" directly**: live testing against `moondream:1.8b` (the small,
low-VRAM model this project uses) found it unreliable for that specific
judgment — some prompt phrasings returned an empty completion outright, and
even when it did respond it sometimes hallucinated plausible-but-wrong
error text rather than reading what was actually on screen. OCR text
matching has none of that unreliability for the text-based error case
(stack traces, compiler errors, exception messages), so it does the actual
detection; the vision model is only asked to *summarize* a problem OCR has
already confirmed exists, with a plain OCR-text fallback (`_fallback_observation`)
if its response comes back empty or unusably short. Purely visual problems
with no on-screen text (an icon-only crash dialog, a chart that looks
wrong) fall outside this gate — a known, accepted gap given the small
model's current reliability, not an oversight.

Deliberately unlike `VoiceLoop`: a crashed background watcher isn't
noticed the way a dead voice pipeline immediately would be, so every tick
is wrapped so one failure (a bad OCR frame, a model hiccup) never kills the
loop — it logs and waits for the next interval instead.
"""

from __future__ import annotations

import asyncio
import contextlib
import io
import time

import pytesseract
import win32gui
from PIL import Image, ImageChops

from bruce.ai.providers.base import ChatMessage, LLMProvider
from bruce.core.config import get_settings
from bruce.core.events import EventBus
from bruce.core.logging import get_logger
from bruce.plugins.builtin.desktop_plugin import _show_notification
from bruce.plugins.builtin.screen_plugin import _capture_screen

logger = get_logger(__name__)

_THUMBNAIL_SIZE = (64, 64)

_DIALOG_CLASS = "#32770"
_IDE_TITLE_MARKERS = ("Visual Studio Code", "PyCharm", "IntelliJ IDEA", "Visual Studio")
_TERMINAL_TITLE_MARKERS = ("PowerShell", "Command Prompt", "Windows Terminal")
_TERMINAL_CLASS_MARKERS = ("ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS")
_BROWSER_TITLE_MARKERS = ("Google Chrome", "Mozilla Firefox", "Microsoft Edge")

_ERROR_KEYWORDS = (
    "error",
    "exception",
    "traceback",
    "failed",
    "failure",
    "fatal",
    "panic",
    "stack trace",
    "syntax error",
    "crash",
    "unhandled",
    "denied",
)

_PROMPT_TEMPLATE = (
    "On-screen text detected via OCR on a {label} window titled '{title}':\n"
    '"{ocr_text}"\n\n'
    "Summarize the error or problem in one short sentence."
)


def _contains_error_keyword(text: str) -> bool:
    lowered = text.lower()
    return any(keyword in lowered for keyword in _ERROR_KEYWORDS)


def _ocr_text(image: Image.Image) -> str:
    pytesseract.pytesseract.tesseract_cmd = get_settings().screen.tesseract_path
    try:
        return pytesseract.image_to_string(image).strip()
    except Exception:
        logger.exception("vision_ocr_failed")
        return ""


def _fallback_observation(ocr_text: str) -> str:
    for line in ocr_text.splitlines():
        if _contains_error_keyword(line):
            return f"Possible problem detected: {line.strip()}"
    return f"Possible problem detected in on-screen text: {ocr_text[:200].strip()}"


def _detect_focused_window() -> tuple[str, str]:
    """Returns (label, title). label is one of ide/terminal/browser/dialog/other."""
    hwnd = win32gui.GetForegroundWindow()
    title = win32gui.GetWindowText(hwnd) or ""
    class_name = win32gui.GetClassName(hwnd) or ""

    if class_name == _DIALOG_CLASS:
        return "dialog", title
    if any(marker in title for marker in _IDE_TITLE_MARKERS):
        return "ide", title
    if any(marker in title for marker in _TERMINAL_TITLE_MARKERS) or any(
        marker in class_name for marker in _TERMINAL_CLASS_MARKERS
    ):
        return "terminal", title
    if any(marker in title for marker in _BROWSER_TITLE_MARKERS):
        return "browser", title
    return "other", title


class VisionLoop:
    def __init__(
        self,
        provider: LLMProvider,
        event_bus: EventBus,
        capture_interval_seconds: int,
        min_notification_interval_seconds: int,
        change_threshold: float,
        monitor_index: int,
    ) -> None:
        self._provider = provider
        self._events = event_bus
        self._capture_interval = capture_interval_seconds
        self._min_notification_interval = min_notification_interval_seconds
        self._change_threshold = change_threshold
        self._monitor_index = monitor_index

        self._task: asyncio.Task | None = None
        self._last_thumbnail: Image.Image | None = None
        self._last_notification_at: float = float("-inf")

    def start(self) -> None:
        if self._task is not None:
            return
        self._task = asyncio.create_task(self._run())
        logger.info("vision_loop_started")

    async def stop(self) -> None:
        if self._task is None:
            return
        self._task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await self._task
        self._task = None
        logger.info("vision_loop_stopped")

    async def _run(self) -> None:
        while True:
            await asyncio.sleep(self._capture_interval)
            try:
                await self._tick()
            except Exception:
                logger.exception("vision_tick_failed")

    async def _tick(self) -> None:
        image = await asyncio.to_thread(_capture_screen, self._monitor_index)

        thumbnail = image.resize(_THUMBNAIL_SIZE).convert("L")
        changed = self._changed_enough(thumbnail)
        self._last_thumbnail = thumbnail
        if not changed:
            return

        ocr_text = await asyncio.to_thread(_ocr_text, image)
        if not _contains_error_keyword(ocr_text):
            return

        label, title = _detect_focused_window()
        observation = await self._analyze(image, ocr_text, label, title)

        now = time.monotonic()
        if now - self._last_notification_at < self._min_notification_interval:
            return
        self._last_notification_at = now

        await _show_notification("Bruce noticed something", observation)
        await self._events.publish(
            "vision.alert_raised", {"observation": observation, "window": title}
        )

    def _changed_enough(self, thumbnail: Image.Image) -> bool:
        if self._last_thumbnail is None:
            return True
        diff = ImageChops.difference(thumbnail, self._last_thumbnail)
        histogram = diff.histogram()
        total_pixels = thumbnail.size[0] * thumbnail.size[1]
        changed_pixels = sum(count for value, count in enumerate(histogram) if value > 10)
        return (changed_pixels / total_pixels) >= self._change_threshold

    async def _analyze(self, image: Image.Image, ocr_text: str, label: str, title: str) -> str:
        """OCR already confirmed a problem is likely present (see module
        docstring); this only tries to get a nicer one-sentence summary from
        the vision model, falling back to the raw OCR match if that call
        fails or comes back unusably short."""
        buf = io.BytesIO()
        image.save(buf, format="PNG")
        prompt = _PROMPT_TEMPLATE.format(label=label, title=title, ocr_text=ocr_text[:500])
        message = ChatMessage(role="user", content=prompt, images=[buf.getvalue()])
        try:
            response = await self._provider.chat([message], temperature=0.2)
            text = response.content.strip()
        except Exception:
            logger.exception("vision_analysis_failed")
            text = ""
        if len(text) >= 5:
            return text
        return _fallback_observation(ocr_text)
