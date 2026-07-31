"""Builds a VoiceLoop from config.

Kept separate from `main.py`'s `build_container` so it can be invoked lazily
(from `POST /api/voice/enable`) without paying the model-loading cost at
server startup when `voice.enabled` is false. The pipeline-stack imports
below are deferred into `build_voice_loop()`'s own body (not module top
level) for the same reason: `main.py` imports `build_voice_loop` itself
unconditionally, and `voice/audio_io.py` imports `sounddevice`, which needs
a real PortAudio library present -- importing it eagerly at module load
would fail on any host/container without one, even with voice disabled.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from bruce.core.config import Settings

if TYPE_CHECKING:
    from bruce.ai.conversation import ConversationManager
    from bruce.automation.pending_actions import PendingActionManager
    from bruce.core.events import EventBus
    from bruce.voice.pipeline import VoiceLoop


def resolve_wake_word_model(settings: Settings, raw: str) -> str:
    """`raw` is either a pretrained openWakeWord model name (e.g. "hey_jarvis",
    resolved from its own bundled resources) or a project-relative path to a
    custom .onnx model — resolved against PROJECT_ROOT only in the latter case."""
    if "/" in raw or "\\" in raw:
        return str(settings.resolve_path(raw))
    return raw


def build_voice_loop(
    settings: Settings,
    conversation: ConversationManager,
    pending_actions: PendingActionManager,
    event_bus: EventBus,
) -> VoiceLoop:
    from bruce.voice.audio_io import AudioIO
    from bruce.voice.pipeline import VoiceLoop
    from bruce.voice.stt import Transcriber
    from bruce.voice.tts import Speaker
    from bruce.voice.vad import SILERO_FRAME_SAMPLES, SileroVad
    from bruce.voice.wake_word import WakeWordDetector

    voice = settings.voice

    audio_io = AudioIO(
        sample_rate=voice.sample_rate,
        frame_samples=SILERO_FRAME_SAMPLES,
        input_device=voice.input_device,
        output_device=voice.output_device,
    )
    wake_word = WakeWordDetector(
        model_path_or_name=resolve_wake_word_model(settings, voice.wake_word_model_path),
        threshold=voice.wake_word_threshold,
    )
    vad = SileroVad(
        model_path=str(settings.resolve_path(voice.vad_model_path)),
        sample_rate=voice.sample_rate,
    )
    transcriber = Transcriber(
        model_size=voice.stt_model_size,
        device=voice.stt_device,
        compute_type=voice.stt_compute_type,
    )
    speaker = Speaker(
        {lang: str(settings.resolve_path(path)) for lang, path in voice.tts_voices.items()}
    )

    return VoiceLoop(
        audio_io=audio_io,
        wake_word=wake_word,
        vad=vad,
        transcriber=transcriber,
        speaker=speaker,
        conversation=conversation,
        pending_actions=pending_actions,
        event_bus=event_bus,
        sample_rate=voice.sample_rate,
        frame_samples=SILERO_FRAME_SAMPLES,
        wake_word_threshold=voice.wake_word_threshold,
        vad_threshold=voice.vad_threshold,
        silence_timeout_ms=voice.silence_timeout_ms,
        max_utterance_ms=voice.max_utterance_seconds * 1000,
        barge_in_enabled=voice.barge_in_enabled,
    )
