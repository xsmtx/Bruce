from __future__ import annotations

from bruce.voice.vad import UtteranceSegmenter


def make_segmenter(**overrides):
    defaults = dict(
        frame_duration_ms=20.0,
        threshold=0.5,
        silence_timeout_ms=100.0,  # 5 frames
        max_utterance_ms=1000.0,  # 50 frames
    )
    defaults.update(overrides)
    return UtteranceSegmenter(**defaults)


def test_silence_only_never_starts():
    seg = make_segmenter()
    events = [seg.process(0.1) for _ in range(20)]
    assert all(e is None for e in events)


def test_speech_triggers_started_immediately():
    seg = make_segmenter()
    assert seg.process(0.9) == "started"


def test_sustained_silence_ends_utterance():
    seg = make_segmenter()
    seg.process(0.9)  # started
    events = [seg.process(0.1) for _ in range(4)]
    assert all(e is None for e in events)  # not yet timed out (4 frames = 80ms < 100ms)
    assert seg.process(0.1) == "ended"  # 5th silent frame reaches 100ms


def test_brief_silence_does_not_end_utterance():
    seg = make_segmenter()
    seg.process(0.9)  # started
    for _ in range(3):  # 60ms of silence, below the 100ms timeout
        assert seg.process(0.1) is None
    assert seg.process(0.9) is None  # speech resumes, resets silence counter
    for _ in range(4):
        assert seg.process(0.1) is None
    assert seg.process(0.1) == "ended"


def test_max_utterance_forces_end_even_without_silence():
    seg = make_segmenter(max_utterance_ms=100.0)  # 5 frames
    assert seg.process(0.9) == "started"
    assert seg.process(0.9) is None
    assert seg.process(0.9) is None
    assert seg.process(0.9) is None
    assert seg.process(0.9) == "ended"  # 5th frame of continuous speech hits max duration


def test_reset_clears_state():
    seg = make_segmenter()
    seg.process(0.9)
    seg.reset()
    events = [seg.process(0.1) for _ in range(10)]
    assert all(e is None for e in events)  # no lingering "ended" from before reset


def test_new_utterance_can_start_after_one_ends():
    seg = make_segmenter()
    seg.process(0.9)
    for _ in range(4):
        seg.process(0.1)
    assert seg.process(0.1) == "ended"
    assert seg.process(0.9) == "started"
