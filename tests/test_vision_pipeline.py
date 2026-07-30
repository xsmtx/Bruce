"""VisionLoop tests: the vision-model call itself is stubbed (`StubProvider`
from conftest.py, same convention as test_voice_pipeline.py); screen capture,
OCR, and window detection are monkeypatched — no real screenshot, Tesseract,
or GPU call.
"""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
from PIL import Image

from bruce.core.events import EventBus
from bruce.vision import pipeline as vision_pipeline
from bruce.vision.pipeline import VisionLoop, _detect_focused_window, _fallback_observation


def _solid_image(color: tuple[int, int, int]) -> Image.Image:
    return Image.new("RGB", (100, 100), color=color)


def _make_loop(provider, *, change_threshold=0.02, min_notification_interval=300):
    return VisionLoop(
        provider=provider,
        event_bus=EventBus(),
        capture_interval_seconds=45,
        min_notification_interval_seconds=min_notification_interval,
        change_threshold=change_threshold,
        monitor_index=0,
    )


@pytest.fixture(autouse=True)
def _mocks(monkeypatch):
    monkeypatch.setattr(vision_pipeline, "_capture_screen", lambda *_: _solid_image((1, 1, 1)))
    monkeypatch.setattr(vision_pipeline, "_ocr_text", lambda *_: "")
    notify = AsyncMock(return_value="Notification shown")
    monkeypatch.setattr(vision_pipeline, "_show_notification", notify)
    monkeypatch.setattr(vision_pipeline, "_detect_focused_window", lambda: ("other", "Some Window"))
    return notify


def _events_list(loop) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    loop._events.subscribe("vision.alert_raised", lambda e: events.append((e.topic, e.payload)))
    return events


async def test_ocr_gate_skips_vision_call_when_no_error_keywords(make_stub_provider, monkeypatch):
    monkeypatch.setattr(vision_pipeline, "_ocr_text", lambda *_: "just some normal text")
    provider = make_stub_provider(reply="A stack trace is visible.")
    loop = _make_loop(provider)
    events = _events_list(loop)

    await loop._tick()

    assert provider.received_messages == []
    assert events == []


async def test_real_observation_fires_notification_and_event(
    _mocks, make_stub_provider, monkeypatch
):
    monkeypatch.setattr(vision_pipeline, "_ocr_text", lambda *_: "Traceback: ZeroDivisionError")
    provider = make_stub_provider(reply="A ZeroDivisionError traceback is visible.")
    loop = _make_loop(provider)
    events = _events_list(loop)

    await loop._tick()

    _mocks.assert_awaited_once()
    assert "ZeroDivisionError" in _mocks.call_args.args[1]
    assert len(events) == 1
    assert events[0][0] == "vision.alert_raised"
    assert "ZeroDivisionError" in events[0][1]["observation"]


async def test_falls_back_to_ocr_text_when_vision_response_too_short(
    _mocks, make_stub_provider, monkeypatch
):
    monkeypatch.setattr(vision_pipeline, "_ocr_text", lambda *_: "some noise\nFatal error: X")
    provider = make_stub_provider(reply="")  # simulates the empty-response failure mode found live
    loop = _make_loop(provider)
    events = _events_list(loop)

    await loop._tick()

    assert len(events) == 1
    assert "Fatal error: X" in events[0][1]["observation"]


async def test_unchanged_screen_skips_ocr_and_vision_call_entirely(make_stub_provider, monkeypatch):
    monkeypatch.setattr(vision_pipeline, "_capture_screen", lambda *_: _solid_image((5, 5, 5)))
    ocr_calls: list[str] = []
    monkeypatch.setattr(
        vision_pipeline, "_ocr_text", lambda *_: ocr_calls.append(1) or "Traceback: X"
    )
    provider = make_stub_provider(reply="A traceback is visible.")
    loop = _make_loop(provider)

    await loop._tick()
    assert len(ocr_calls) == 1
    assert len(provider.received_messages) == 1

    await loop._tick()
    assert len(ocr_calls) == 1  # unchanged screen -> OCR (and the vision call) never run again
    assert len(provider.received_messages) == 1


async def test_rate_limiting_suppresses_rapid_repeat_notifications(
    _mocks, make_stub_provider, monkeypatch
):
    colors = iter([(1, 1, 1), (2, 2, 2)])
    monkeypatch.setattr(vision_pipeline, "_capture_screen", lambda *_: _solid_image(next(colors)))
    monkeypatch.setattr(vision_pipeline, "_ocr_text", lambda *_: "Fatal error: X")
    provider = make_stub_provider(reply="A crash dialog is visible.")
    loop = _make_loop(provider, min_notification_interval=300)

    await loop._tick()
    await loop._tick()

    assert _mocks.await_count == 1


def test_fallback_observation_prefers_line_with_keyword():
    text = "line one\nFatal error: disk full\nline three"
    assert _fallback_observation(text) == "Possible problem detected: Fatal error: disk full"


def test_fallback_observation_without_keyword_line_uses_raw_text():
    text = "no keyword line matches this at all"
    assert _fallback_observation(text).startswith("Possible problem detected in on-screen text:")


@pytest.mark.parametrize(
    ("title", "class_name", "expected_label"),
    [
        ("main.py - Visual Studio Code", "Chrome_WidgetWin_1", "ide"),
        ("Windows PowerShell", "ConsoleWindowClass", "terminal"),
        ("untitled - Windows Terminal", "CASCADIA_HOSTING_WINDOW_CLASS", "terminal"),
        ("Bruce - Google Chrome", "Chrome_WidgetWin_1", "browser"),
        ("Confirm", "#32770", "dialog"),
        ("Explorer", "CabinetWClass", "other"),
    ],
)
def test_focused_window_label_detection(monkeypatch, title, class_name, expected_label):
    monkeypatch.setattr(vision_pipeline.win32gui, "GetForegroundWindow", lambda: 1234)
    monkeypatch.setattr(vision_pipeline.win32gui, "GetWindowText", lambda _hwnd: title)
    monkeypatch.setattr(vision_pipeline.win32gui, "GetClassName", lambda _hwnd: class_name)

    label, detected_title = _detect_focused_window()

    assert label == expected_label
    assert detected_title == title


async def test_start_stop_lifecycle(make_stub_provider):
    provider = make_stub_provider(reply="")
    loop = _make_loop(provider)

    loop.start()
    task = loop._task
    assert task is not None

    loop.start()  # second start is a no-op
    assert loop._task is task

    await loop.stop()
    assert loop._task is None

    await loop.stop()  # idempotent
    assert loop._task is None
