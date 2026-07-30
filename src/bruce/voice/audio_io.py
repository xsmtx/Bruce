"""sounddevice-backed audio I/O.

Bridges PortAudio's callback thread into asyncio via a plain `queue.Queue`
(the standard, well-tested pattern for this — PortAudio callbacks must never
touch the asyncio event loop directly). Playback is chunked into ~100ms
pieces so barge-in interruption is checked frequently rather than only
between whole sentences.
"""

from __future__ import annotations

import asyncio
import queue
from collections.abc import AsyncIterator, Callable, Iterable

import numpy as np
import sounddevice as sd

from bruce.core.logging import get_logger

logger = get_logger(__name__)


class AudioIO:
    def __init__(
        self,
        sample_rate: int,
        frame_samples: int,
        input_device: str | int | None = None,
        output_device: str | int | None = None,
    ) -> None:
        self._sample_rate = sample_rate
        self._frame_samples = frame_samples
        self._input_device = input_device
        self._output_device = output_device
        self._capture_queue: queue.Queue[np.ndarray] = queue.Queue()
        self._input_stream: sd.InputStream | None = None

    def start_capture(self) -> None:
        if self._input_stream is not None:
            return

        def _callback(
            indata: np.ndarray, frames: int, time_info: object, status: sd.CallbackFlags
        ) -> None:
            if status:
                logger.warning("audio_input_status", status=str(status))
            self._capture_queue.put(indata[:, 0].copy())

        self._input_stream = sd.InputStream(
            samplerate=self._sample_rate,
            channels=1,
            dtype="int16",
            blocksize=self._frame_samples,
            device=self._input_device,
            callback=_callback,
        )
        self._input_stream.start()
        logger.info(
            "audio_capture_started", sample_rate=self._sample_rate, device=self._input_device
        )

    def stop_capture(self) -> None:
        if self._input_stream is not None:
            self._input_stream.stop()
            self._input_stream.close()
            self._input_stream = None
            logger.info("audio_capture_stopped")

    async def frames(self) -> AsyncIterator[np.ndarray]:
        """Async generator of int16 mono frames, `frame_samples` long each.
        Never blocks the event loop — the blocking queue read runs in a
        worker thread via `asyncio.to_thread`."""
        while self._input_stream is not None:
            yield await asyncio.to_thread(self._capture_queue.get)

    def play(
        self,
        chunks: Iterable[np.ndarray],
        sample_rate: int,
        should_continue: Callable[[], bool],
        on_chunk_played: Callable[[np.ndarray], None] | None = None,
    ) -> None:
        """Blocking playback of float32 mono chunks — call via `asyncio.to_thread`.

        `should_continue` is polled roughly every 100ms; returning False
        aborts playback immediately (barge-in). `on_chunk_played`, if given,
        receives each sub-chunk as it's written — used to feed the echo
        canceller's reference buffer.
        """
        sub_chunk_samples = max(1, sample_rate // 10)
        stream = sd.OutputStream(
            samplerate=sample_rate, channels=1, dtype="float32", device=self._output_device
        )
        stream.start()
        try:
            for chunk in chunks:
                if not should_continue():
                    return
                for start in range(0, len(chunk), sub_chunk_samples):
                    if not should_continue():
                        return
                    sub = chunk[start : start + sub_chunk_samples]
                    stream.write(sub)
                    if on_chunk_played is not None:
                        on_chunk_played(sub)
        finally:
            stream.stop()
            stream.close()
