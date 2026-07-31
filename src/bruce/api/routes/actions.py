"""Pending-action confirmation: list, approve, deny, and a live event stream.

Approve/deny here are the only places a risky tool call actually executes —
always triggered by a direct human action (a real click), never by the LLM
deciding on its own that the user agreed. See docs/ARCHITECTURE.md's
"Confirmation framework" section.
"""

from __future__ import annotations

import asyncio
import secrets

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect

from bruce.api.deps import get_container
from bruce.api.schemas import PendingActionOut
from bruce.core.config import get_settings
from bruce.core.di import Container
from bruce.core.events import Event
from bruce.core.logging import get_logger

logger = get_logger(__name__)
router = APIRouter()
# See voice.py's ws_router comment: websocket routes can't use the HTTP-only
# require_token dependency applied via include_router(dependencies=...).
ws_router = APIRouter()


@router.get("/actions/pending", response_model=list[PendingActionOut])
async def list_pending(container: Container = Depends(get_container)) -> list[dict]:
    return container.pending_actions.list_pending()


@router.post("/actions/{action_id}/approve", response_model=PendingActionOut)
async def approve_action(action_id: str, container: Container = Depends(get_container)) -> dict:
    try:
        return await container.pending_actions.approve(action_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/actions/{action_id}/deny", response_model=PendingActionOut)
async def deny_action(action_id: str, container: Container = Depends(get_container)) -> dict:
    try:
        return await container.pending_actions.deny(action_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@ws_router.websocket("/ws/action-events")
async def action_events_ws(websocket: WebSocket) -> None:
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

    topics = ["conversation.pending_actions", "automation.action_resolved"]
    for topic in topics:
        container.event_bus.subscribe(topic, handler)

    try:
        while True:
            message = await queue.get()
            await websocket.send_json(message)
    except WebSocketDisconnect:
        logger.info("action_events_ws_disconnected")
    finally:
        for topic in topics:
            container.event_bus.unsubscribe(topic, handler)
