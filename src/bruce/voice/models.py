"""Shared types for the voice pipeline."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class VoiceState(StrEnum):
    IDLE = "idle"  # listening only for the wake word
    LISTENING = "listening"  # wake word triggered; VAD capturing an utterance
    THINKING = "thinking"  # STT done; waiting on the LLM
    SPEAKING = "speaking"  # TTS playing; barge-in armed


@dataclass
class UtteranceResult:
    text: str
    language: str  # ISO 639-1 code, e.g. "en" or "tr"
    language_probability: float
