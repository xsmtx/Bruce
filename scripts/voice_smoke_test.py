"""Standalone hardware/model smoke test — no FastAPI, no LLM required.

Say "hey jarvis", then speak a sentence; it transcribes and speaks it back
so you can verify wake-word triggering, STT accuracy, and TTS audibly,
without needing the full server (or an LLM) running.

Run inside the project venv, after scripts/download_voice_models.py:
    python scripts/voice_smoke_test.py
Ctrl+C to exit.
"""

from __future__ import annotations

import asyncio

import numpy as np

from bruce.core.config import get_settings
from bruce.core.logging import configure_logging, get_logger
from bruce.voice.audio_io import AudioIO
from bruce.voice.dsp import (
    AutomaticGainControl,
    NoiseSuppressor,
    float32_to_int16,
    int16_to_float32,
)
from bruce.voice.factory import resolve_wake_word_model
from bruce.voice.stt import Transcriber
from bruce.voice.tts import Speaker
from bruce.voice.vad import SILERO_FRAME_SAMPLES, SileroVad, UtteranceSegmenter
from bruce.voice.wake_word import WakeWordDetector

logger = get_logger(__name__)


async def main() -> None:
    configure_logging()
    settings = get_settings()
    voice = settings.voice

    print("Loading models (this can take a few seconds)...")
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
    vad = SileroVad(str(settings.resolve_path(voice.vad_model_path)), voice.sample_rate)
    transcriber = Transcriber(voice.stt_model_size, voice.stt_device, voice.stt_compute_type)
    speaker = Speaker({lang: str(settings.resolve_path(p)) for lang, p in voice.tts_voices.items()})

    agc = AutomaticGainControl()
    noise_suppressor = NoiseSuppressor(frame_size=SILERO_FRAME_SAMPLES)
    frame_ms = 1000.0 * SILERO_FRAME_SAMPLES / voice.sample_rate
    segmenter = UtteranceSegmenter(
        frame_duration_ms=frame_ms,
        threshold=voice.vad_threshold,
        silence_timeout_ms=voice.silence_timeout_ms,
        max_utterance_ms=voice.max_utterance_seconds * 1000,
    )

    print('Ready. Say "hey jarvis", then speak a sentence. (Ctrl+C to quit)\n')

    audio_io.start_capture()
    utterance_frames: list[np.ndarray] = []
    listening = False
    try:
        async for raw_frame in audio_io.frames():
            frame_f32 = agc.process(int16_to_float32(raw_frame))

            if not listening:
                noise_suppressor.update_noise_profile(frame_f32)
                score = wake_word.score(float32_to_int16(frame_f32))
                if score >= voice.wake_word_threshold:
                    print("Wake word detected! Listening...")
                    listening = True
                    segmenter.reset()
                    utterance_frames = []
                continue

            suppressed = noise_suppressor.process(frame_f32)
            utterance_frames.append(suppressed)
            event = segmenter.process(vad.speech_probability(frame_f32))
            if event == "ended":
                audio = np.concatenate(utterance_frames)
                print("Transcribing...")
                result = transcriber.transcribe(audio)
                print(
                    f'  Heard ({result.language}, p={result.language_probability:.2f}): '
                    f'"{result.text}"'
                )
                if result.text.strip():
                    print("Speaking it back...")
                    sample_rate = speaker.sample_rate(result.language)
                    chunks = [
                        c.audio_float_array
                        for c in speaker.synthesize_stream(result.text, result.language)
                    ]
                    audio_io.play(chunks, sample_rate, should_continue=lambda: True)
                listening = False
                wake_word.reset()
                vad.reset()
                print('\nSay "hey jarvis" again...')
    except KeyboardInterrupt:
        pass
    finally:
        audio_io.stop_capture()
        print("Stopped.")


if __name__ == "__main__":
    asyncio.run(main())
