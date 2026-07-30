"""faster-whisper wrapper with automatic GPU->CPU fallback.

ctranslate2's GPU path needs system cuDNN/cuBLAS, which isn't guaranteed to
be present even on a machine with a working NVIDIA driver (Ollama bundles
its own CUDA runtime internally; that doesn't install system-wide cuDNN).

Critically, ctranslate2 defers actually loading those CUDA libraries until
the *first inference call* — constructing `WhisperModel(device="cuda")`
succeeds even when the CUDA runtime is unusable, and the failure only
surfaces later, mid-conversation. So the fallback check here runs a real
(tiny, silent) transcription at load time, not just construction, to force
that lazy loading to happen now and fail fast if it's going to fail at all.
"""

from __future__ import annotations

import numpy as np
from faster_whisper import WhisperModel

from bruce.core.logging import get_logger
from bruce.voice.models import UtteranceResult

logger = get_logger(__name__)

_SMOKE_TEST_AUDIO = np.zeros(16000, dtype=np.float32)  # 1s of silence


class Transcriber:
    def __init__(self, model_size: str, device: str, compute_type: str) -> None:
        try:
            model = WhisperModel(model_size, device=device, compute_type=compute_type)
            _run_smoke_test(model)
            self._model = model
            logger.info("stt_loaded", model=model_size, device=device, compute_type=compute_type)
        except Exception:
            logger.warning(
                "stt_gpu_load_failed_falling_back_to_cpu", model=model_size, exc_info=True
            )
            self._model = WhisperModel(model_size, device="cpu", compute_type="int8")
            _run_smoke_test(self._model)
            logger.info("stt_loaded", model=model_size, device="cpu", compute_type="int8")

    def transcribe(self, audio: np.ndarray) -> UtteranceResult:
        """`audio`: float32 mono PCM in [-1, 1] at 16kHz.

        No internal VAD filtering — the voice pipeline already segments
        utterances before this is called, so re-filtering here would just
        add redundant work and surprising edge cases.
        """
        segments, info = self._model.transcribe(audio, language=None, vad_filter=False)
        text = " ".join(segment.text.strip() for segment in segments).strip()
        return UtteranceResult(
            text=text,
            language=info.language,
            language_probability=info.language_probability,
        )


def _run_smoke_test(model: WhisperModel) -> None:
    segments, _ = model.transcribe(_SMOKE_TEST_AUDIO, language="en")
    list(segments)  # the generator is lazy — force it to actually run inference
