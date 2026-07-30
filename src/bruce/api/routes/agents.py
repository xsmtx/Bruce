"""Live transparency for the multi-agent Coordinator: a WebSocket streaming
`agent.architecture_decided`/`agent.plan_created`/`agent.review_verdict`/
`agent.security_verdict` events as they happen, mirroring
`api/routes/actions.py`'s `/ws/action-events` exactly.
"""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from bruce.core.di import Container
from bruce.core.events import Event
from bruce.core.logging import get_logger

logger = get_logger(__name__)
router = APIRouter()


@router.websocket("/ws/agent-events")
async def agent_events_ws(websocket: WebSocket) -> None:
    await websocket.accept()
    container: Container = websocket.app.state.container
    queue: asyncio.Queue[dict] = asyncio.Queue()

    def handler(event: Event) -> None:
        queue.put_nowait({"topic": event.topic, "payload": event.payload})

    topics = [
        "agent.architecture_decided",
        "agent.plan_created",
        "agent.review_verdict",
        "agent.security_verdict",
    ]
    for topic in topics:
        container.event_bus.subscribe(topic, handler)

    try:
        while True:
            message = await queue.get()
            await websocket.send_json(message)
    except WebSocketDisconnect:
        logger.info("agent_events_ws_disconnected")
    finally:
        for topic in topics:
            container.event_bus.unsubscribe(topic, handler)
