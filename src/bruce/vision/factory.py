"""Builds a VisionLoop from config.

Kept separate from `main.py`'s `build_container`, mirroring `voice/factory.py`
-- including deferring the pipeline import into `build_vision_loop()`'s own
body: `vision/pipeline.py` imports `win32gui` (Windows-only) plus
`desktop_plugin`/`screen_plugin`, so importing it eagerly at module load
would fail on any host/container without those, even with vision disabled.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from bruce.core.config import Settings

if TYPE_CHECKING:
    from bruce.core.events import EventBus
    from bruce.vision.pipeline import VisionLoop


def build_vision_loop(settings: Settings, event_bus: EventBus) -> VisionLoop:
    """Vision support is Ollama-only for now (see `ai/providers/base.py`'s
    `ChatMessage.images` docstring) — a dedicated `OllamaProvider` is built
    here regardless of `settings.llm.provider`, rather than going through
    the provider-agnostic registry."""
    from bruce.ai.providers.ollama_provider import OllamaProvider
    from bruce.vision.pipeline import VisionLoop

    vision = settings.vision
    provider = OllamaProvider(
        base_url=settings.llm.base_url, model=vision.model, keep_alive=settings.llm.keep_alive
    )
    return VisionLoop(
        provider=provider,
        event_bus=event_bus,
        capture_interval_seconds=vision.capture_interval_seconds,
        min_notification_interval_seconds=vision.min_notification_interval_seconds,
        change_threshold=vision.change_threshold,
        monitor_index=vision.monitor_index,
    )
