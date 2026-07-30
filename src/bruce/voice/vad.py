"""Voice activity detection: Silero VAD (via raw onnxruntime, no torch) plus a
pure utterance-boundary state machine.

`SileroVad` and `UtteranceSegmenter` are deliberately separate: the former
touches a real model, the latter is pure logic over probabilities and is
fully unit-testable without any model or audio hardware.

Silero VAD's ONNX export (LSTM-state version, as bundled by openWakeWord)
takes `input` (float32 audio), `sr` (int64 sample rate), and `h`/`c` LSTM
state tensors of shape (2, batch, 64); it returns a speech probability plus
updated state. Verified against the actual model file's input/output
metadata rather than assumed from memory.
"""

from __future__ import annotations

import numpy as np
import onnxruntime as ort

# Silero's LSTM-state VAD was trained on specific chunk sizes; 512 samples
# (32ms) at 16kHz is one of the officially supported sizes and keeps latency low.
SILERO_FRAME_SAMPLES = 512


class SileroVad:
    def __init__(self, model_path: str, sample_rate: int = 16000) -> None:
        self._session = ort.InferenceSession(model_path, providers=["CPUExecutionProvider"])
        self._sample_rate = np.array(sample_rate, dtype=np.int64)
        self._h = np.zeros((2, 1, 64), dtype=np.float32)
        self._c = np.zeros((2, 1, 64), dtype=np.float32)

    def reset(self) -> None:
        self._h = np.zeros((2, 1, 64), dtype=np.float32)
        self._c = np.zeros((2, 1, 64), dtype=np.float32)

    def speech_probability(self, frame: np.ndarray) -> float:
        """`frame`: float32 mono PCM in [-1, 1], ideally SILERO_FRAME_SAMPLES long."""
        x = frame.reshape(1, -1).astype(np.float32)
        output, self._h, self._c = self._session.run(
            ["output", "hn", "cn"],
            {"input": x, "sr": self._sample_rate, "h": self._h, "c": self._c},
        )
        return float(output[0][0])


class UtteranceSegmenter:
    """Pure state machine: feed per-frame speech probabilities, get utterance
    start/end boundaries back. No audio, no models — trivially unit-testable.
    """

    def __init__(
        self,
        frame_duration_ms: float,
        threshold: float = 0.5,
        silence_timeout_ms: float = 900,
        max_utterance_ms: float = 30_000,
    ) -> None:
        self._frame_ms = frame_duration_ms
        self._threshold = threshold
        self._silence_timeout_ms = silence_timeout_ms
        self._max_utterance_ms = max_utterance_ms
        self._in_utterance = False
        self._silence_ms = 0.0
        self._utterance_ms = 0.0

    def process(self, speech_probability: float) -> str | None:
        """Returns "started", "ended", or None for this frame."""
        is_speech = speech_probability >= self._threshold

        if not self._in_utterance:
            if is_speech:
                self._in_utterance = True
                self._silence_ms = 0.0
                self._utterance_ms = self._frame_ms
                return "started"
            return None

        self._utterance_ms += self._frame_ms
        self._silence_ms = 0.0 if is_speech else self._silence_ms + self._frame_ms

        timed_out = self._silence_ms >= self._silence_timeout_ms
        overran = self._utterance_ms >= self._max_utterance_ms
        if timed_out or overran:
            self._in_utterance = False
            self._silence_ms = 0.0
            self._utterance_ms = 0.0
            return "ended"

        return None

    def reset(self) -> None:
        self._in_utterance = False
        self._silence_ms = 0.0
        self._utterance_ms = 0.0
