"""Voice pipeline control: status, live enable/disable (no server restart
needed), and a WebSocket event stream for UI status indicators."""

from __future__ import annotations

import asyncio
import secrets

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect

from bruce.api.deps import get_container
from bruce.api.schemas import VoiceStatusOut
from bruce.core.config import get_settings
from bruce.core.di import Container
from bruce.core.events import Event
from bruce.core.logging import get_logger
from bruce.voice.factory import build_voice_loop

logger = get_logger(__name__)
router = APIRouter()
# Websocket routes get their own router: main.py applies the HTTP-only
# `require_token` dependency to `router` via `include_router(dependencies=...)`,
# which FastAPI cannot resolve for a WebSocket scope (no `Request` object) --
# websocket routes below do their own manual token check instead.
ws_router = APIRouter()

_VOICE_TOPICS = [
    "voice.state_changed",
    "voice.wake_detected",
    "voice.utterance_transcribed",
    "voice.speaking_interrupted",
    "voice.turn_failed",
    "voice.mic_level",
    "voice.tts_level",
]


@router.get("/voice/status", response_model=VoiceStatusOut)
async def voice_status(container: Container = Depends(get_container)) -> VoiceStatusOut:
    loop = container.voice_loop
    return VoiceStatusOut(
        enabled=container.settings.voice.enabled,
        running=loop is not None and loop.is_running,
        state=loop.state.value if loop is not None else "idle",
    )


@router.post("/voice/enable", response_model=VoiceStatusOut)
async def enable_voice(container: Container = Depends(get_container)) -> VoiceStatusOut:
    if container.voice_loop is None:
        try:
            container.voice_loop = build_voice_loop(
                container.settings,
                container.conversation_manager,
                container.pending_actions,
                container.event_bus,
            )
        except Exception as exc:
            logger.exception("voice_loop_build_failed")
            raise HTTPException(
                status_code=400,
                detail=(
                    "Could not load the voice pipeline. Have you run "
                    f"scripts/download_voice_models.py? ({exc})"
                ),
            ) from exc

    try:
        container.voice_loop.start()
    except Exception as exc:
        logger.exception("voice_loop_start_failed")
        raise HTTPException(
            status_code=400, detail=f"Could not start the voice pipeline: {exc}"
        ) from exc

    return VoiceStatusOut(enabled=True, running=True, state=container.voice_loop.state.value)


@router.post("/voice/disable", response_model=VoiceStatusOut)
async def disable_voice(container: Container = Depends(get_container)) -> VoiceStatusOut:
    if container.voice_loop is not None:
        await container.voice_loop.stop()
    return VoiceStatusOut(enabled=False, running=False, state="idle")


@ws_router.websocket("/ws/voice-events")
async def voice_events_ws(websocket: WebSocket) -> None:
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

    for topic in _VOICE_TOPICS:
        container.event_bus.subscribe(topic, handler)

    try:
        while True:
            message = await queue.get()
            await websocket.send_json(message)
    except WebSocketDisconnect:
        logger.info("voice_events_ws_disconnected")
    finally:
        for topic in _VOICE_TOPICS:
            container.event_bus.unsubscribe(topic, handler)
