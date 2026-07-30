"""Builds a VisionLoop from config.

Kept separate from `main.py`'s `build_container`, mirroring `voice/factory.py`.
"""

from __future__ import annotations

from bruce.ai.providers.ollama_provider import OllamaProvider
from bruce.core.config import Settings
from bruce.core.events import EventBus
from bruce.vision.pipeline import VisionLoop


def build_vision_loop(settings: Settings, event_bus: EventBus) -> VisionLoop:
    """Vision support is Ollama-only for now (see `ai/providers/base.py`'s
    `ChatMessage.images` docstring) — a dedicated `OllamaProvider` is built
    here regardless of `settings.llm.provider`, rather than going through
    the provider-agnostic registry."""
    vision = settings.vision
    provider = OllamaProvider(base_url=settings.llm.base_url, model=vision.model)
    return VisionLoop(
        provider=provider,
        event_bus=event_bus,
        capture_interval_seconds=vision.capture_interval_seconds,
        min_notification_interval_seconds=vision.min_notification_interval_seconds,
        change_threshold=vision.change_threshold,
        monitor_index=vision.monitor_index,
    )
