"""Live transparency for the multi-agent Coordinator: a WebSocket streaming
`agent.architecture_decided`/`agent.plan_created`/`agent.review_verdict`/
`agent.security_verdict` events as they happen, mirroring
`api/routes/actions.py`'s `/ws/action-events` exactly.
"""

from __future__ import annotations

import asyncio
import secrets

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect

from bruce.api.deps import get_container
from bruce.api.schemas import AgentRunOut, AgentsStatusOut
from bruce.core.config import get_settings
from bruce.core.di import Container
from bruce.core.events import Event
from bruce.core.logging import get_logger

logger = get_logger(__name__)
router = APIRouter()
# See voice.py's ws_router comment: websocket routes can't use the HTTP-only
# require_token dependency applied via include_router(dependencies=...).
ws_router = APIRouter()


@router.get("/agents/active", response_model=AgentsStatusOut)
async def get_active_agent_runs(container: Container = Depends(get_container)) -> AgentsStatusOut:
    if container.agent_coordinator is None:
        return AgentsStatusOut(enabled=False, runs=[])

    runs = [
        AgentRunOut(
            session_id=run.session_id,
            phase=run.phase,
            executor=run.executor,
            round=run.round,
            started_at=run.started_at.isoformat(),
            updated_at=run.updated_at.isoformat(),
        )
        for run in container.agent_coordinator.get_active_runs()
    ]
    return AgentsStatusOut(enabled=True, runs=runs)


@ws_router.websocket("/ws/agent-events")
async def agent_events_ws(websocket: WebSocket) -> None:
    token = get_settings().server.api_token
    if token is not None:
        provided = websocket.query_params.get("token", "")
        if not secrets.compare_digest(provided, token):
            await websocket.close(code=1008)
            return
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
