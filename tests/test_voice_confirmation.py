"""Voice confirmation: the next utterance after a pending action is created
is matched against a deterministic EN/TR yes/no wordlist in application
code — never sent to the LLM for interpretation. See pipeline.py's
`_match_yes_no` and docs/ARCHITECTURE.md's "Confirmation framework" section
for why that distinction matters.
"""

from __future__ import annotations

import asyncio

import pytest

from bruce.voice.models import UtteranceResult
from bruce.voice.pipeline import VoiceLoop, _match_yes_no
from tests.test_voice_pipeline import (
    FakeSpeaker,
    FakeTranscriber,
    FakeVad,
    FakeWakeWord,
    ScriptedFrames,
)


class FakePendingActionManager:
    def __init__(self) -> None:
        self.approved: list[str] = []
        self.denied: list[str] = []

    async def approve(self, action_id: str) -> dict:
        self.approved.append(action_id)
        return {"id": action_id, "status": "executed"}

    async def deny(self, action_id: str) -> dict:
        self.denied.append(action_id)
        return {"id": action_id, "status": "denied"}


@pytest.mark.parametrize(
    "text,expected",
    [
        ("yes", True),
        ("Yes, do it", True),
        ("evet onayla", True),
        ("tamam", True),
        ("no", False),
        ("no, cancel that", False),
        ("hayır iptal et", False),
        ("what's the weather", None),
        ("", None),
    ],
)
def test_match_yes_no(text, expected):
    assert _match_yes_no(text) == expected


def _make_loop(conversation_manager, pending_actions, bus, transcriber):
    return VoiceLoop(
        # only the wake frame; the confirmation branch short-circuits _run_turn
        audio_io=ScriptedFrames(count=1),
        wake_word=FakeWakeWord(scores=[0.9]),
        vad=FakeVad(probs=[]),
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


async def test_yes_reply_approves_without_calling_the_llm(event_collector, conversation_manager):
    bus, events = event_collector
    fake_pending = FakePendingActionManager()
    transcriber = FakeTranscriber(
        UtteranceResult(text="yes", language="en", language_probability=0.9)
    )

    loop = _make_loop(conversation_manager, fake_pending, bus, transcriber)
    loop._awaiting_confirmation = [{"id": "action-1"}]

    # Directly drive one utterance-end cycle rather than the full wake+VAD
    # loop — the mechanism under test is _run_turn's confirmation branch.
    remaining = await loop._handle_utterance_end([])

    assert remaining == []
    assert fake_pending.approved == ["action-1"]
    assert fake_pending.denied == []
    assert loop._awaiting_confirmation is None
    assert loop.state.value == "idle"

    # The LLM/conversation manager must never have been involved.
    turns = conversation_manager._memory.get_recent_turns(VoiceLoop.SESSION_ID)
    assert turns == []


async def test_no_reply_denies_without_calling_the_llm(event_collector, conversation_manager):
    bus, _ = event_collector
    fake_pending = FakePendingActionManager()
    transcriber = FakeTranscriber(
        UtteranceResult(text="no, cancel that", language="en", language_probability=0.9)
    )

    loop = _make_loop(conversation_manager, fake_pending, bus, transcriber)
    loop._awaiting_confirmation = [{"id": "action-1"}]

    await loop._handle_utterance_end([])

    assert fake_pending.denied == ["action-1"]
    assert fake_pending.approved == []


async def test_unrelated_reply_falls_through_to_a_normal_command(
    event_collector, conversation_manager
):
    bus, events = event_collector
    fake_pending = FakePendingActionManager()
    transcriber = FakeTranscriber(
        UtteranceResult(text="what's the weather like", language="en", language_probability=0.9)
    )

    loop = _make_loop(conversation_manager, fake_pending, bus, transcriber)
    loop._awaiting_confirmation = [{"id": "action-1"}]

    await asyncio.wait_for(loop._handle_utterance_end([]), timeout=5)

    assert fake_pending.approved == []
    assert fake_pending.denied == []
    assert loop._awaiting_confirmation is None

    # It WAS forwarded to the conversation manager as a normal turn.
    turns = conversation_manager._memory.get_recent_turns(VoiceLoop.SESSION_ID)
    assert any(t.role == "user" and t.content == "what's the weather like" for t in turns)
