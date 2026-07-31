"""Chat endpoints: SSE for the web UI, WebSocket for future streaming clients
(voice pipeline will reuse the WS path in a later phase)."""

from __future__ import annotations

import json
import secrets

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse

from bruce.api.deps import get_container
from bruce.api.schemas import ChatRequest
from bruce.core.config import get_settings
from bruce.core.di import Container
from bruce.core.logging import get_logger

logger = get_logger(__name__)
router = APIRouter()
# See voice.py's ws_router comment: websocket routes can't use the HTTP-only
# require_token dependency applied via include_router(dependencies=...).
ws_router = APIRouter()


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


@router.post("/chat")
async def chat(
    body: ChatRequest, container: Container = Depends(get_container)
) -> StreamingResponse:
    async def event_stream():
        try:
            async for chunk in container.conversation_manager.stream_reply(
                body.session_id, body.message
            ):
                yield _sse("chunk", {"text": chunk})
            yield _sse("done", {})
        except Exception as exc:
            logger.exception("chat_stream_failed", session_id=body.session_id)
            yield _sse("error", {"message": str(exc)})

    return StreamingResponse(event_stream(), media_type="text/event-stream")


@ws_router.websocket("/ws/chat")
async def chat_ws(websocket: WebSocket) -> None:
    token = get_settings().server.api_token
    if token is not None:
        provided = websocket.query_params.get("token", "")
        if not secrets.compare_digest(provided, token):
            await websocket.close(code=1008)
            return
    await websocket.accept()
    container: Container = websocket.app.state.container
    try:
        while True:
            raw = await websocket.receive_json()
            session_id = raw.get("session_id", "default")
            message = raw.get("message", "")
            try:
                async for chunk in container.conversation_manager.stream_reply(session_id, message):
                    await websocket.send_json({"type": "chunk", "text": chunk})
                await websocket.send_json({"type": "done"})
            except Exception as exc:
                logger.exception("chat_ws_stream_failed", session_id=session_id)
                await websocket.send_json({"type": "error", "message": str(exc)})
    except WebSocketDisconnect:
        logger.info("chat_ws_disconnected")
