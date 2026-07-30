"""Wraps openWakeWord for wake-phrase detection.

Loaded from a config path/name, verified live against the actual package API
(`Model.models` dict keys, `predict()` return shape) rather than assumed. The
pretrained "hey_jarvis" model is the Phase 2a default; swapping in a
custom-trained "Hey Bruce" model (see docs/wake_word_training.md) is a config
edit — `wakeword_models=[path]` accepts either a pretrained name or a
filesystem path to a custom .onnx model.
"""

from __future__ import annotations

import numpy as np
from openwakeword.model import Model

# openWakeWord scores frames in multiples of 80ms (1280 samples at 16kHz);
# shorter inputs are internally buffered, adding detection latency.
FRAME_SAMPLES = 1280


class WakeWordDetector:
    def __init__(self, model_path_or_name: str, threshold: float = 0.5) -> None:
        self._model = Model(wakeword_models=[model_path_or_name], inference_framework="onnx")
        self._threshold = threshold
        self._model_key = next(iter(self._model.models.keys()))

    def score(self, frame: np.ndarray) -> float:
        """`frame`: int16 mono PCM, ideally FRAME_SAMPLES long."""
        scores = self._model.predict(frame)
        return float(scores.get(self._model_key, 0.0))

    def is_triggered(self, frame: np.ndarray) -> bool:
        return self.score(frame) >= self._threshold

    def reset(self) -> None:
        self._model.reset()
