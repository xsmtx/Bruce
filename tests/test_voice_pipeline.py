"""VoiceLoop state-machine tests with wake word/VAD/STT/TTS/audio hardware
mocked (same pattern as Phase 1's StubProvider) — but a REAL ConversationManager
+ MemoryManager, so these also verify the voice pipeline actually drives a
genuine conversation turn, not just its own internal transitions.
"""

from __future__ import annotations

import asyncio
import time

import numpy as np
import pytest

from bruce.voice.models import UtteranceResult
from bruce.voice.pipeline import VoiceLoop


class ScriptedFrames:
    """Fake AudioIO yielding a fixed number of dummy frames, then stopping —
    drives VoiceLoop's main task to a natural, awaitable completion."""

    def __init__(self, count: int, frame_size: int = 512) -> None:
        self._count = count
        self._frame_size = frame_size

    def start_capture(self) -> None:
        pass

    def stop_capture(self) -> None:
        pass

    async def frames(self):
        for _ in range(self._count):
            yield np.zeros(self._frame_size, dtype=np.int16)
            await asyncio.sleep(0)

    def play(self, chunks, sample_rate, should_continue, on_chunk_played=None) -> None:
        for chunk in chunks:
            if not should_continue():
                return
            if on_chunk_played is not None:
                on_chunk_played(chunk)


class QueuedFrames:
    """Fake AudioIO backed by a shared asyncio.Queue — closer to the real
    queue.Queue bridge, and needed for the barge-in test since both the main
    loop and the barge-in monitor pull frames concurrently."""

    def __init__(self, frame_size: int = 512) -> None:
        self._queue: asyncio.Queue = asyncio.Queue()
        self._frame_size = frame_size

    def push(self, n: int = 1) -> None:
        for _ in range(n):
            self._queue.put_nowait(np.zeros(self._frame_size, dtype=np.int16))

    def start_capture(self) -> None:
        pass

    def stop_capture(self) -> None:
        pass

    async def frames(self):
        while True:
            yield await self._queue.get()

    def play(self, chunks, sample_rate, should_continue, on_chunk_played=None) -> None:
        for chunk in chunks:
            if not should_continue():
                return
            time.sleep(0.05)  # let the concurrent barge-in monitor observe queued frames first
            if on_chunk_played is not None:
                on_chunk_played(chunk)


class FakeWakeWord:
    def __init__(self, scores: list[float]) -> None:
        self._scores = iter(scores)

    def score(self, frame: np.ndarray) -> float:
        return next(self._scores)

    def reset(self) -> None:
        pass


class FakeVad:
    def __init__(self, probs: list[float]) -> None:
        self._probs = iter(probs)

    def speech_probability(self, frame: np.ndarray) -> float:
        return next(self._probs)

    def reset(self) -> None:
        pass


class FakeTranscriber:
    def __init__(self, result: UtteranceResult) -> None:
        self._result = result

    def transcribe(self, audio: np.ndarray) -> UtteranceResult:
        return self._result


class FakeChunk:
    def __init__(self, n: int = 160) -> None:
        self.audio_float_array = np.zeros(n, dtype=np.float32)


class FakeSpeaker:
    def sample_rate(self, language: str) -> int:
        return 22050

    def synthesize_stream(self, text: str, language: str):
        yield FakeChunk()


async def test_happy_path_wake_listen_think_speak_idle(
    event_collector, conversation_manager, pending_actions
):
    bus, events = event_collector
    # 1 wake frame + 3 listening frames (speech, silence, silence)
    audio_io = ScriptedFrames(count=4)
    wake_word = FakeWakeWord(scores=[0.9])
    vad = FakeVad(probs=[0.9, 0.1, 0.1])
    transcriber = FakeTranscriber(
        UtteranceResult(text="hello bruce", language="en", language_probability=0.95)
    )

    loop = VoiceLoop(
        audio_io=audio_io,
        wake_word=wake_word,
        vad=vad,
        transcriber=transcriber,
        speaker=FakeSpeaker(),
        conversation=conversation_manager,
        pending_actions=pending_actions,
        event_bus=bus,
        sample_rate=16000,
        frame_samples=512,
        wake_word_threshold=0.5,
        vad_threshold=0.5,
        silence_timeout_ms=64,  # 2 frames at 32ms
        max_utterance_ms=30_000,
        barge_in_enabled=False,
    )

    loop.start()
    await asyncio.wait_for(loop._task, timeout=5)

    topics = [t for t, _ in events]
    assert "voice.wake_detected" in topics
    assert ("voice.utterance_transcribed", {"text": "hello bruce", "language": "en"}) in events

    state_sequence = [p["state"] for t, p in events if t == "voice.state_changed"]
    assert state_sequence == ["listening", "thinking", "speaking", "idle"]
    assert loop.state.value == "idle"

    # The transcribed text should have actually reached the conversation turn.
    turns = conversation_manager._memory.get_recent_turns(VoiceLoop.SESSION_ID)
    assert any(t.role == "user" and t.content == "hello bruce" for t in turns)
    assert any(t.role == "assistant" for t in turns)


async def test_mic_level_events_published_during_run(
    event_collector, conversation_manager, pending_actions
):
    """voice.mic_level isn't a topic event_collector's fixture subscribes
    to, so this uses its own dedicated collector on the same bus rather
    than touching the shared fixture."""
    bus, _ = event_collector
    mic_level_events: list[dict] = []
    bus.subscribe("voice.mic_level", lambda e: mic_level_events.append(e.payload))

    audio_io = ScriptedFrames(count=4)
    wake_word = FakeWakeWord(scores=[0.9])
    vad = FakeVad(probs=[0.9, 0.1, 0.1])
    transcriber = FakeTranscriber(
        UtteranceResult(text="hello bruce", language="en", language_probability=0.95)
    )

    loop = VoiceLoop(
        audio_io=audio_io,
        wake_word=wake_word,
        vad=vad,
        transcriber=transcriber,
        speaker=FakeSpeaker(),
        conversation=conversation_manager,
        pending_actions=pending_actions,
        event_bus=bus,
        sample_rate=16000,
        frame_samples=512,
        wake_word_threshold=0.5,
        vad_threshold=0.5,
        silence_timeout_ms=64,
        max_utterance_ms=30_000,
        barge_in_enabled=False,
    )

    loop.start()
    await asyncio.wait_for(loop._task, timeout=5)

    assert len(mic_level_events) >= 1
    for payload in mic_level_events:
        assert 0.0 <= payload["level"] <= 1.0


async def test_tts_level_events_published_during_run(
    event_collector, conversation_manager, pending_actions
):
    """voice.tts_level fires from on_chunk_played, which runs on a worker
    thread (AudioIO.play() via asyncio.to_thread) -- this exercises the
    real asyncio.run_coroutine_threadsafe handoff back onto the event loop,
    not just a same-thread publish."""
    bus, _ = event_collector
    tts_level_events: list[dict] = []
    bus.subscribe("voice.tts_level", lambda e: tts_level_events.append(e.payload))

    audio_io = ScriptedFrames(count=4)
    wake_word = FakeWakeWord(scores=[0.9])
    vad = FakeVad(probs=[0.9, 0.1, 0.1])
    transcriber = FakeTranscriber(
        UtteranceResult(text="hello bruce", language="en", language_probability=0.95)
    )

    loop = VoiceLoop(
        audio_io=audio_io,
        wake_word=wake_word,
        vad=vad,
        transcriber=transcriber,
        speaker=FakeSpeaker(),
        conversation=conversation_manager,
        pending_actions=pending_actions,
        event_bus=bus,
        sample_rate=16000,
        frame_samples=512,
        wake_word_threshold=0.5,
        vad_threshold=0.5,
        silence_timeout_ms=64,
        max_utterance_ms=30_000,
        barge_in_enabled=False,
    )

    loop.start()
    await asyncio.wait_for(loop._task, timeout=5)

    assert len(tts_level_events) >= 1
    for payload in tts_level_events:
        assert 0.0 <= payload["level"] <= 1.0


async def test_empty_transcript_returns_to_idle_without_a_reply(
    event_collector, conversation_manager, pending_actions
):
    bus, events = event_collector
    audio_io = ScriptedFrames(count=4)
    wake_word = FakeWakeWord(scores=[0.9])
    vad = FakeVad(probs=[0.9, 0.1, 0.1])
    transcriber = FakeTranscriber(UtteranceResult(text="", language="en", language_probability=0.1))

    loop = VoiceLoop(
        audio_io=audio_io,
        wake_word=wake_word,
        vad=vad,
        transcriber=transcriber,
        speaker=FakeSpeaker(),
        conversation=conversation_manager,
        pending_actions=pending_actions,
        event_bus=bus,
        sample_rate=16000,
        frame_samples=512,
        wake_word_threshold=0.5,
        vad_threshold=0.5,
        silence_timeout_ms=64,
        max_utterance_ms=30_000,
        barge_in_enabled=False,
    )

    loop.start()
    await asyncio.wait_for(loop._task, timeout=5)

    state_sequence = [p["state"] for t, p in events if t == "voice.state_changed"]
    assert state_sequence == ["listening", "thinking", "idle"]  # no "speaking" — nothing to say
    turns = conversation_manager._memory.get_recent_turns(VoiceLoop.SESSION_ID)
    assert turns == []


async def test_barge_in_interrupts_speaking_and_returns_to_listening(
    event_collector, conversation_manager, pending_actions
):
    bus, events = event_collector
    audio_io = QueuedFrames()
    audio_io.push(1 + 3 + 3)  # wake + (speech, silence, silence) + 3 interruption frames

    wake_word = FakeWakeWord(scores=[0.9])
    vad = FakeVad(probs=[0.9, 0.1, 0.1, 0.9, 0.9, 0.9])
    transcriber = FakeTranscriber(
        UtteranceResult(text="hello bruce", language="en", language_probability=0.95)
    )

    loop = VoiceLoop(
        audio_io=audio_io,
        wake_word=wake_word,
        vad=vad,
        transcriber=transcriber,
        speaker=FakeSpeaker(),
        conversation=conversation_manager,
        pending_actions=pending_actions,
        event_bus=bus,
        sample_rate=16000,
        frame_samples=512,
        wake_word_threshold=0.5,
        vad_threshold=0.5,
        silence_timeout_ms=64,
        max_utterance_ms=30_000,
        barge_in_enabled=True,
    )

    loop.start()
    try:
        for _ in range(100):
            if any(t == "voice.speaking_interrupted" for t, _ in events):
                break
            await asyncio.sleep(0.02)
        else:
            pytest.fail("barge-in was never detected within the timeout")
    finally:
        await loop.stop()

    state_sequence = [p["state"] for t, p in events if t == "voice.state_changed"]
    assert state_sequence[:4] == ["listening", "thinking", "speaking", "listening"]
