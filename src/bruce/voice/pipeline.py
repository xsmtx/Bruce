"""VoiceLoop: the always-listening state machine.

IDLE (wake-word listening) -> LISTENING (VAD capturing an utterance) ->
THINKING (STT done, LLM streaming) -> SPEAKING (TTS playing, barge-in armed)
-> back to IDLE, or back to LISTENING if the user interrupts.

A single capture frame size (512 samples / 32ms at 16kHz — Silero VAD's
native chunk size) is used throughout; openWakeWord tolerates this size fine
(it buffers internally to its own 80ms scoring window).

Barge-in note: echo cancellation here is best-effort (see dsp.EchoCanceller
and docs/ARCHITECTURE.md) — the reference buffer is time-aligned by simple
buffering, not a shared sample clock. Reliable barge-in depends primarily on
physical mic/speaker isolation (a headset), which is this machine's default
input device.

Deliberately out of scope: resuming a previous explanation after handling an
interruption ("conversational memory" of *where* a reply left off). This
loop always treats the interruption as the new turn — a real, working
behavior — without the added complexity of tracking and resuming abandoned
replies.
"""

from __future__ import annotations

import asyncio
import contextlib
import re
import threading
from collections.abc import AsyncIterator

import numpy as np

from bruce.ai.conversation import ConversationManager
from bruce.automation.pending_actions import PendingActionManager
from bruce.core.events import Event, EventBus
from bruce.core.logging import get_logger
from bruce.voice.audio_io import AudioIO
from bruce.voice.dsp import (
    AutomaticGainControl,
    EchoCanceller,
    NoiseSuppressor,
    compute_level,
    float32_to_int16,
    int16_to_float32,
    resample,
)
from bruce.voice.models import VoiceState
from bruce.voice.stt import Transcriber
from bruce.voice.tts import Speaker
from bruce.voice.vad import SileroVad, UtteranceSegmenter
from bruce.voice.wake_word import WakeWordDetector

logger = get_logger(__name__)

_SENTENCE_BOUNDARY_RE = re.compile(r"(?<=[.!?…])\s+")
_BARGE_IN_CONFIRM_FRAMES = 3  # ~96ms of sustained speech at 32ms/frame

# Deliberately deterministic keyword matching, not LLM interpretation — the
# model must never be the thing that decides a risky action was approved
# (see docs/ARCHITECTURE.md's "Confirmation framework" section).
_WORD_RE = re.compile(r"[a-zçğıöşü']+")
_YES_WORDS = {"yes", "yeah", "yep", "sure", "confirm", "approve", "evet", "onayla", "tamam", "olur"}
_NO_WORDS = {"no", "nope", "cancel", "deny", "stop", "hayır", "hayir", "iptal", "yapma", "dur"}
_CONFIRMATION_PHRASES = {
    "en": {True: "Okay, done.", False: "Okay, cancelled."},
    "tr": {True: "Tamam, hallettim.", False: "Tamam, iptal ettim."},
}


def _match_yes_no(text: str) -> bool | None:
    words = set(_WORD_RE.findall(text.lower()))
    if words & _YES_WORDS:
        return True
    if words & _NO_WORDS:
        return False
    return None


class _ReferenceBuffer:
    """Best-effort echo-reference buffer: recently-played TTS audio,
    resampled to the mic's sample rate, for approximate-alignment AEC. Not
    sample-clock-synced to the mic — see module docstring."""

    def __init__(self, target_sample_rate: int, max_seconds: float = 2.0) -> None:
        self._target_sr = target_sample_rate
        self._max_samples = int(target_sample_rate * max_seconds)
        self._buffer = np.zeros(0, dtype=np.float32)

    def push(self, chunk: np.ndarray, source_sample_rate: int) -> None:
        resampled = resample(chunk, source_sample_rate, self._target_sr)
        self._buffer = np.concatenate([self._buffer, resampled])[-self._max_samples :]

    def pop_matching(self, n: int) -> np.ndarray | None:
        if len(self._buffer) < n:
            return None
        return self._buffer[-n:]


async def _stream_sentences(text_chunks: AsyncIterator[str]) -> AsyncIterator[str]:
    """Groups an incrementally-arriving text stream into complete sentences,
    yielding each as soon as it's complete so TTS can start speaking it
    before later sentences (or even the full reply) exist."""
    buffer = ""
    async for piece in text_chunks:
        buffer += piece
        parts = _SENTENCE_BOUNDARY_RE.split(buffer)
        *complete, buffer = parts
        for sentence in complete:
            if sentence.strip():
                yield sentence.strip()
    if buffer.strip():
        yield buffer.strip()


class VoiceLoop:
    SESSION_ID = "voice"

    def __init__(
        self,
        audio_io: AudioIO,
        wake_word: WakeWordDetector,
        vad: SileroVad,
        transcriber: Transcriber,
        speaker: Speaker,
        conversation: ConversationManager,
        pending_actions: PendingActionManager,
        event_bus: EventBus,
        sample_rate: int,
        frame_samples: int,
        wake_word_threshold: float,
        vad_threshold: float,
        silence_timeout_ms: float,
        max_utterance_ms: float,
        barge_in_enabled: bool,
    ) -> None:
        self._audio_io = audio_io
        self._wake_word = wake_word
        self._vad = vad
        self._transcriber = transcriber
        self._speaker = speaker
        self._conversation = conversation
        self._pending_actions = pending_actions
        self._events = event_bus
        self._sample_rate = sample_rate
        self._frame_ms = 1000.0 * frame_samples / sample_rate
        self._wake_word_threshold = wake_word_threshold
        self._vad_threshold = vad_threshold
        self._barge_in_enabled = barge_in_enabled

        self._agc = AutomaticGainControl()
        self._noise_suppressor = NoiseSuppressor(frame_size=frame_samples)
        self._echo_canceller = EchoCanceller()
        self._segmenter = UtteranceSegmenter(
            frame_duration_ms=self._frame_ms,
            threshold=vad_threshold,
            silence_timeout_ms=silence_timeout_ms,
            max_utterance_ms=max_utterance_ms,
        )

        # Frames arrive every ~32ms at the pipeline's native config;
        # publishing a mic-level event on every single one (~31/sec) would
        # be needless WS/render churn for a simple bar meter, so this
        # throttles to roughly 10Hz. Frame-duration-based rather than a
        # hardcoded frame count, so it stays correct if frame_samples/
        # sample_rate ever change. Shared between `_run()` and
        # `_monitor_barge_in()` since only one of the two is ever actively
        # consuming frames at a given moment (never concurrently).
        self._level_throttle_frames = max(1, round(100.0 / self._frame_ms))
        self._level_frame_counter = 0

        self._state = VoiceState.IDLE
        self._task: asyncio.Task | None = None
        self._awaiting_confirmation: list[dict] | None = None
        self._events.subscribe("conversation.pending_actions", self._on_pending_actions)

    async def _maybe_publish_level(self, raw_frame: np.ndarray) -> None:
        self._level_frame_counter += 1
        if self._level_frame_counter < self._level_throttle_frames:
            return
        self._level_frame_counter = 0
        level = compute_level(int16_to_float32(raw_frame))
        await self._events.publish("voice.mic_level", {"level": level})

    def _on_pending_actions(self, event: Event) -> None:
        if event.payload.get("session_id") == self.SESSION_ID:
            self._awaiting_confirmation = event.payload.get("actions", [])

    @property
    def state(self) -> VoiceState:
        return self._state

    @property
    def is_running(self) -> bool:
        return self._task is not None

    def start(self) -> None:
        if self._task is not None:
            return
        self._audio_io.start_capture()
        self._task = asyncio.create_task(self._run())
        logger.info("voice_loop_started")

    async def stop(self) -> None:
        if self._task is None:
            return
        self._task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await self._task
        self._task = None
        self._audio_io.stop_capture()
        self._state = VoiceState.IDLE
        logger.info("voice_loop_stopped")

    async def _set_state(self, state: VoiceState) -> None:
        self._state = state
        await self._events.publish("voice.state_changed", {"state": state.value})

    async def _run(self) -> None:
        utterance_frames: list[np.ndarray] = []
        async for raw_frame in self._audio_io.frames():
            await self._maybe_publish_level(raw_frame)
            frame_f32 = self._agc.process(int16_to_float32(raw_frame))

            if self._state == VoiceState.IDLE:
                self._noise_suppressor.update_noise_profile(frame_f32)
                wake_frame = float32_to_int16(frame_f32)
                if self._wake_word.score(wake_frame) >= self._wake_word_threshold:
                    logger.info("wake_word_detected")
                    await self._events.publish("voice.wake_detected", {})
                    self._segmenter.reset()
                    utterance_frames = []
                    await self._set_state(VoiceState.LISTENING)
                continue

            if self._state == VoiceState.LISTENING:
                suppressed = self._noise_suppressor.process(frame_f32)
                utterance_frames.append(suppressed)
                event = self._segmenter.process(self._vad.speech_probability(frame_f32))
                if event == "ended":
                    utterance_frames = await self._handle_utterance_end(utterance_frames)
                continue

            # THINKING/SPEAKING run to completion synchronously inside
            # _handle_utterance_end before the loop observes another frame.

    async def _handle_utterance_end(self, frames: list[np.ndarray]) -> list[np.ndarray]:
        try:
            return await self._run_turn(frames)
        except Exception:
            # Anything unexpected here (a model call failing, a provider
            # hiccup, etc.) must not kill _run()'s task — that would silently
            # stop the whole voice loop mid-conversation with no recovery.
            logger.exception("voice_turn_failed")
            await self._events.publish("voice.turn_failed", {})
            await self._set_state(VoiceState.IDLE)
            self._wake_word.reset()
            self._vad.reset()
            return []

    async def _run_turn(self, frames: list[np.ndarray]) -> list[np.ndarray]:
        await self._set_state(VoiceState.THINKING)
        audio = np.concatenate(frames) if frames else np.zeros(0, dtype=np.float32)
        result = await asyncio.to_thread(self._transcriber.transcribe, audio)
        await self._events.publish(
            "voice.utterance_transcribed",
            {"text": result.text, "language": result.language},
        )

        if not result.text.strip():
            await self._set_state(VoiceState.IDLE)
            self._wake_word.reset()
            return []

        if self._awaiting_confirmation is not None:
            decision = _match_yes_no(result.text)
            actions = self._awaiting_confirmation
            self._awaiting_confirmation = None
            if decision is not None:
                await self._resolve_pending_via_voice(actions, decision, result.language)
                await self._set_state(VoiceState.IDLE)
                self._wake_word.reset()
                return []
            # No yes/no match — fall through and treat this as a normal new command.

        await self._set_state(VoiceState.SPEAKING)
        sentence_stream = _stream_sentences(
            self._conversation.stream_reply(self.SESSION_ID, result.text)
        )
        interruption_frames = await self._speak_sentences(sentence_stream, result.language)

        if interruption_frames is None:
            await self._set_state(VoiceState.IDLE)
            self._wake_word.reset()
            self._vad.reset()
            return []

        await self._events.publish("voice.speaking_interrupted", {})
        await self._set_state(VoiceState.LISTENING)
        self._segmenter.reset()
        for _ in interruption_frames:
            self._segmenter.process(1.0)  # these frames were already confirmed as speech
        return list(interruption_frames)

    async def _resolve_pending_via_voice(
        self, actions: list[dict], approve: bool, language: str
    ) -> None:
        for action in actions:
            if approve:
                await self._pending_actions.approve(action["id"])
            else:
                await self._pending_actions.deny(action["id"])

        phrases = _CONFIRMATION_PHRASES.get(language, _CONFIRMATION_PHRASES["en"])
        await self._set_state(VoiceState.SPEAKING)

        async def _one_sentence() -> AsyncIterator[str]:
            yield phrases[approve]

        await self._speak_sentences(_one_sentence(), language)

    async def _speak_sentences(
        self, sentences: AsyncIterator[str], language: str
    ) -> list[np.ndarray] | None:
        """Synthesizes and plays sentences as they arrive. Returns the
        captured interruption frames if the user barged in, or None if
        speech completed naturally."""
        cancel_event = threading.Event()
        reference_buffer = _ReferenceBuffer(target_sample_rate=self._sample_rate)
        sample_rate = self._speaker.sample_rate(language)
        loop = asyncio.get_running_loop()

        def should_continue() -> bool:
            return not cancel_event.is_set()

        def on_chunk_played(chunk: np.ndarray) -> None:
            reference_buffer.push(chunk, sample_rate)
            # AudioIO.play() runs on a worker thread (asyncio.to_thread below),
            # so this callback fires off the event loop -- EventBus.publish is
            # async and can't be awaited directly here (audio_io.py's own
            # docstring: "PortAudio callbacks must never touch the asyncio
            # event loop directly"). Fire-and-forget, same as mic_level.
            level = compute_level(chunk)
            asyncio.run_coroutine_threadsafe(
                self._events.publish("voice.tts_level", {"level": level}), loop
            )

        monitor_task = (
            asyncio.create_task(self._monitor_barge_in(cancel_event, reference_buffer))
            if self._barge_in_enabled
            else None
        )

        try:
            async for sentence in sentences:
                if cancel_event.is_set():
                    break
                pcm_chunks = await asyncio.to_thread(
                    self._synthesize_sentence, sentence, language
                )
                await asyncio.to_thread(
                    self._audio_io.play, pcm_chunks, sample_rate, should_continue, on_chunk_played
                )
        finally:
            cancel_event.set()

        if monitor_task is None:
            return None

        if not monitor_task.done():
            monitor_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await monitor_task
            return None

        try:
            return monitor_task.result()
        except Exception:
            logger.exception("barge_in_monitor_failed")
            return None

    def _synthesize_sentence(self, sentence: str, language: str) -> list[np.ndarray]:
        chunks = self._speaker.synthesize_stream(sentence, language)
        return [chunk.audio_float_array for chunk in chunks]

    async def _monitor_barge_in(
        self, cancel_event: threading.Event, reference_buffer: _ReferenceBuffer
    ) -> list[np.ndarray] | None:
        """Runs concurrently with playback. Returns captured speech frames if
        the user interrupted, or None once playback ends without one."""
        consecutive_speech = 0
        captured: list[np.ndarray] = []
        async for raw_frame in self._audio_io.frames():
            if cancel_event.is_set():
                return None
            await self._maybe_publish_level(raw_frame)
            frame_f32 = self._agc.process(int16_to_float32(raw_frame))
            reference = reference_buffer.pop_matching(len(frame_f32))
            frame_for_vad = (
                self._echo_canceller.process(reference, frame_f32)
                if reference is not None
                else frame_f32
            )
            prob = self._vad.speech_probability(frame_for_vad)
            if prob >= self._vad_threshold:
                consecutive_speech += 1
                captured.append(self._noise_suppressor.process(frame_for_vad))
            else:
                consecutive_speech = 0
                captured = []
            if consecutive_speech >= _BARGE_IN_CONFIRM_FRAMES:
                cancel_event.set()
                return captured
        return None
