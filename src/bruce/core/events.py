"""A minimal async in-process pub/sub event bus.

This is the seam later phases hook into without touching the core: the voice
pipeline will publish `speech.transcribed`, the vision agent will publish
`screen.changed`, proactive monitors will publish `alert.raised`, etc. Phase 1
only uses it for conversation lifecycle events, but the bus itself is general.
"""

from __future__ import annotations

import asyncio
from collections import defaultdict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from bruce.core.logging import get_logger

logger = get_logger(__name__)

Handler = Callable[["Event"], Awaitable[None] | None]


@dataclass(frozen=True)
class Event:
    topic: str
    payload: dict[str, Any] = field(default_factory=dict)


class EventBus:
    def __init__(self) -> None:
        self._subscribers: dict[str, list[Handler]] = defaultdict(list)

    def subscribe(self, topic: str, handler: Handler) -> None:
        self._subscribers[topic].append(handler)

    def unsubscribe(self, topic: str, handler: Handler) -> None:
        handlers = self._subscribers.get(topic, [])
        if handler in handlers:
            handlers.remove(handler)

    async def publish(self, topic: str, payload: dict[str, Any] | None = None) -> None:
        event = Event(topic=topic, payload=payload or {})
        for handler in list(self._subscribers.get(topic, [])):
            try:
                result = handler(event)
                if asyncio.iscoroutine(result):
                    await result
            except Exception:
                logger.exception("event_handler_failed", topic=topic)


_bus = EventBus()


def get_event_bus() -> EventBus:
    return _bus
