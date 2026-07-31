from __future__ import annotations

import numpy as np

from bruce.voice.dsp import (
    AutomaticGainControl,
    EchoCanceller,
    NoiseSuppressor,
    compute_level,
    resample,
)


def _tone(amplitude: float, freq: float = 440.0, n: int = 512, sr: int = 16000) -> np.ndarray:
    t = np.arange(n) / sr
    return (amplitude * np.sin(2 * np.pi * freq * t)).astype(np.float32)


class TestAutomaticGainControl:
    def test_amplifies_quiet_signal_toward_target(self):
        agc = AutomaticGainControl(target_rms=0.1, attack=0.9, release=0.9)
        quiet = _tone(0.01)
        out = quiet
        for _ in range(30):
            out = agc.process(quiet)
        out_rms = float(np.sqrt(np.mean(out**2)))
        assert out_rms > 0.05  # moved well toward the 0.1 target from ~0.007 input RMS

    def test_does_not_amplify_true_silence(self):
        agc = AutomaticGainControl()
        silence = np.zeros(320, dtype=np.float32)
        assert np.allclose(agc.process(silence), 0.0)

    def test_attenuates_loud_signal(self):
        agc = AutomaticGainControl(target_rms=0.05, attack=0.9, release=0.9, max_gain=8.0)
        loud = _tone(0.9)
        out = loud
        for _ in range(30):
            out = agc.process(loud)
        out_rms = float(np.sqrt(np.mean(out**2)))
        loud_rms = float(np.sqrt(np.mean(loud**2)))
        assert out_rms < loud_rms


class TestNoiseSuppressor:
    def test_passthrough_before_profile_learned(self):
        ns = NoiseSuppressor(frame_size=256)
        frame = np.full(256, 0.1, dtype=np.float32)
        assert np.array_equal(ns.process(frame), frame)

    def test_suppresses_noise_matching_learned_profile(self):
        rng = np.random.default_rng(42)
        frame_size = 512
        noise_amp = 0.05
        ns = NoiseSuppressor(frame_size=frame_size, oversubtraction=1.5, spectral_floor=0.05)
        for _ in range(20):
            noise = (noise_amp * rng.standard_normal(frame_size)).astype(np.float32)
            ns.update_noise_profile(noise)

        test_noise = (noise_amp * rng.standard_normal(frame_size)).astype(np.float32)
        cleaned = ns.process(test_noise)

        input_energy = float(np.sum(test_noise**2))
        output_energy = float(np.sum(cleaned**2))
        assert output_energy < input_energy * 0.5

    def test_mostly_preserves_a_strong_tone_relative_to_windowing_alone(self):
        # process() applies a Hann window before the FFT round-trip, which by
        # itself reduces energy to ~mean(hann**2) =~ 0.375 of the original —
        # so "preserved" is judged against windowing-only, not the raw tone.
        rng = np.random.default_rng(7)
        frame_size = 512
        ns = NoiseSuppressor(frame_size=frame_size)
        for _ in range(20):
            ns.update_noise_profile((0.02 * rng.standard_normal(frame_size)).astype(np.float32))

        tone = _tone(0.3, n=frame_size)
        window = np.hanning(frame_size).astype(np.float32)
        windowed_only_energy = float(np.sum((tone * window) ** 2))
        cleaned_energy = float(np.sum(ns.process(tone) ** 2))
        assert cleaned_energy > windowed_only_energy * 0.7


class TestEchoCanceller:
    def test_residual_energy_drops_as_filter_adapts(self):
        rng = np.random.default_rng(0)
        taps = 32
        impulse_response = np.zeros(taps)
        impulse_response[0] = 0.8
        impulse_response[5] = 0.3
        impulse_response[10] = -0.2

        chunk_size = 256
        n_chunks = 60
        # One continuous reference/echo pair, then sliced into chunks — the
        # echo must depend on samples spanning chunk boundaries (as it would
        # acoustically) for this to exercise EchoCanceller's cross-chunk tail
        # handling correctly. Convolving each chunk independently instead
        # would silently discard that continuity and understate convergence.
        full_reference = (rng.standard_normal(chunk_size * n_chunks) * 0.3).astype(np.float32)
        full_echo = np.convolve(full_reference, impulse_response, mode="full")[
            : len(full_reference)
        ].astype(np.float32)

        ec = EchoCanceller(filter_taps=taps, step=0.5)
        energies = []
        for i in range(n_chunks):
            reference = full_reference[i * chunk_size : (i + 1) * chunk_size]
            echo = full_echo[i * chunk_size : (i + 1) * chunk_size]
            cleaned = ec.process(reference, echo)  # mic == pure echo, no near-end speech
            energies.append(float(np.mean(cleaned**2)))

        early_avg = float(np.mean(energies[:5]))
        late_avg = float(np.mean(energies[-5:]))
        assert late_avg < early_avg * 1e-6

    def test_rejects_mismatched_chunk_lengths(self):
        ec = EchoCanceller(filter_taps=16)
        with_pytest_raises = False
        try:
            ec.process(np.zeros(10, dtype=np.float32), np.zeros(20, dtype=np.float32))
        except ValueError:
            with_pytest_raises = True
        assert with_pytest_raises


class TestResample:
    def test_identity_when_rates_match(self):
        x = np.array([1.0, 2.0, 3.0], dtype=np.float32)
        assert np.array_equal(resample(x, 16000, 16000), x)

    def test_changes_length_proportionally(self):
        x = np.zeros(2205, dtype=np.float32)  # 0.1s at 22050Hz
        out = resample(x, 22050, 16000)
        assert abs(len(out) - 1600) <= 2  # ~0.1s at 16000Hz


class TestComputeLevel:
    def test_true_silence_is_zero(self):
        assert compute_level(np.zeros(512, dtype=np.float32)) == 0.0

    def test_full_scale_tone_is_near_one(self):
        assert compute_level(_tone(1.0)) > 0.9

    def test_quiet_tone_is_low_but_nonzero(self):
        level = compute_level(_tone(0.01))
        assert 0.0 < level < 0.5

    def test_louder_tone_scores_higher_than_quieter_tone(self):
        quiet = compute_level(_tone(0.01))
        loud = compute_level(_tone(0.3))
        assert loud > quiet

    def test_result_always_clipped_to_unit_range(self):
        assert 0.0 <= compute_level(_tone(1.0)) <= 1.0
        assert 0.0 <= compute_level(np.zeros(512, dtype=np.float32)) <= 1.0
