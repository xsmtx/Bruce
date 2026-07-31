"""Audio pre-processing primitives: AGC, noise suppression, echo cancellation.

All three operate on float32 mono PCM in [-1, 1] and are pure, independently
testable components (no audio hardware, no ML models) — `pipeline.py` is the
only place that wires them to real microphone/speaker data.

AEC here is deliberately basic (NLMS reference-signal cancellation via
`adaptfilt`), not WebRTC-grade: the real WebRTC/SpeexDSP AEC bindings don't
build on Windows (verified — see docs/ARCHITECTURE.md). This is acceptable
because barge-in reliability depends far more on physical mic/speaker
isolation (e.g. a headset) than on software AEC quality.
"""

from __future__ import annotations

import math

import adaptfilt
import numpy as np
from scipy import fft as sp_fft
from scipy.signal import resample_poly


def int16_to_float32(frame: np.ndarray) -> np.ndarray:
    return (frame.astype(np.float32)) / 32768.0


def float32_to_int16(frame: np.ndarray) -> np.ndarray:
    return np.clip(frame * 32768.0, -32768, 32767).astype(np.int16)


def resample(audio: np.ndarray, orig_sr: int, target_sr: int) -> np.ndarray:
    if orig_sr == target_sr:
        return audio.astype(np.float32)
    divisor = math.gcd(orig_sr, target_sr)
    up, down = target_sr // divisor, orig_sr // divisor
    return resample_poly(audio, up, down).astype(np.float32)


def compute_level(frame: np.ndarray, floor_db: float = -60.0) -> float:
    """A 0-1 mic level for UI meters, dB-mapped rather than raw linear RMS
    -- typical speech RMS in a [-1, 1] signal is only a few percent of full
    scale, so a linear bar would look almost permanently empty except on
    loud peaks. `floor_db..0` maps to `0..1`, matching how real level
    meters render."""
    rms = float(np.sqrt(np.mean(np.square(frame)) + 1e-12))
    db = 20.0 * math.log10(rms + 1e-12)
    return float(np.clip((db - floor_db) / -floor_db, 0.0, 1.0))


class AutomaticGainControl:
    """Rolling-RMS gain normalizer with asymmetric attack/release smoothing."""

    def __init__(
        self,
        target_rms: float = 0.05,
        attack: float = 0.6,
        release: float = 0.05,
        min_gain: float = 0.1,
        max_gain: float = 8.0,
    ) -> None:
        self._target_rms = target_rms
        self._attack = attack
        self._release = release
        self._min_gain = min_gain
        self._max_gain = max_gain
        self._gain = 1.0

    def process(self, frame: np.ndarray) -> np.ndarray:
        rms = float(np.sqrt(np.mean(np.square(frame)) + 1e-9))
        if rms < 1e-6:
            return frame  # near-silence: don't amplify the noise floor
        desired_gain = min(max(self._target_rms / rms, self._min_gain), self._max_gain)
        # Fast attack when reducing gain (avoid clipping a sudden loud sound),
        # slow release when raising it (avoid audibly "pumping" quiet audio).
        coeff = self._attack if desired_gain < self._gain else self._release
        self._gain += coeff * (desired_gain - self._gain)
        return np.clip(frame * self._gain, -1.0, 1.0).astype(np.float32)


class NoiseSuppressor:
    """Spectral-gating noise suppression (Boll 1979 spectral subtraction).

    Call `update_noise_profile()` on frames known to be non-speech (VAD
    negative) to learn the noise floor, and `process()` on every frame.
    """

    def __init__(
        self,
        frame_size: int,
        oversubtraction: float = 1.5,
        spectral_floor: float = 0.05,
        noise_update_rate: float = 0.1,
    ) -> None:
        self._window = np.hanning(frame_size).astype(np.float32)
        self._noise_mag: np.ndarray | None = None
        self._oversubtraction = oversubtraction
        self._floor = spectral_floor
        self._noise_update_rate = noise_update_rate

    def update_noise_profile(self, frame: np.ndarray) -> None:
        mag = np.abs(sp_fft.rfft(frame * self._window))
        if self._noise_mag is None:
            self._noise_mag = mag
        else:
            self._noise_mag = (
                1 - self._noise_update_rate
            ) * self._noise_mag + self._noise_update_rate * mag

    def process(self, frame: np.ndarray) -> np.ndarray:
        if self._noise_mag is None:
            return frame  # no noise profile learned yet — pass through
        spec = sp_fft.rfft(frame * self._window)
        mag = np.abs(spec)
        phase = np.angle(spec)
        clean_mag = np.maximum(mag - self._oversubtraction * self._noise_mag, self._floor * mag)
        clean_spec = clean_mag * np.exp(1j * phase)
        clean_frame = sp_fft.irfft(clean_spec, n=len(frame))
        return clean_frame.astype(np.float32)


class EchoCanceller:
    """Basic NLMS adaptive echo cancellation.

    Feed the currently-playing TTS audio as `reference` and the live mic
    capture as `mic`; returns the mic signal with the estimated echo removed.
    Adapts continuously across calls (filter state persists).
    """

    def __init__(self, filter_taps: int = 256, step: float = 0.1) -> None:
        self._taps = filter_taps
        self._step = step
        self._coeffs = np.zeros(filter_taps, dtype=np.float64)
        self._ref_tail = np.zeros(filter_taps - 1, dtype=np.float64)
        self._mic_tail = np.zeros(filter_taps - 1, dtype=np.float64)

    def process(self, reference: np.ndarray, mic: np.ndarray) -> np.ndarray:
        if len(reference) != len(mic):
            raise ValueError("reference and mic chunks must be the same length")
        u = np.concatenate([self._ref_tail, reference.astype(np.float64)])
        d = np.concatenate([self._mic_tail, mic.astype(np.float64)])
        _, e, w = adaptfilt.nlms(u, d, self._taps, self._step, initCoeffs=self._coeffs)
        self._coeffs = w
        self._ref_tail = u[-(self._taps - 1) :]
        self._mic_tail = d[-(self._taps - 1) :]
        return e.astype(np.float32)
