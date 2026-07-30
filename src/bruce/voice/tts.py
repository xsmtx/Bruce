"""Piper TTS wrapper: one voice per configured language, streaming synthesis.

Synthesizes sentence-by-sentence so playback can start before the full LLM
reply has finished streaming in (see pipeline.py), rather than waiting for
the entire response before speaking anything.
"""

from __future__ import annotations

import re
from collections.abc import Iterator

from piper import PiperVoice
from piper.voice import AudioChunk

from bruce.core.logging import get_logger

logger = get_logger(__name__)

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?…])\s+")


class Speaker:
    def __init__(self, voice_paths: dict[str, str]) -> None:
        self._voices: dict[str, PiperVoice] = {}
        for lang, path in voice_paths.items():
            try:
                self._voices[lang] = PiperVoice.load(path)
                logger.info("tts_voice_loaded", language=lang, path=path)
            except Exception:
                logger.warning("tts_voice_load_failed", language=lang, path=path, exc_info=True)

    def available_languages(self) -> list[str]:
        return list(self._voices.keys())

    def sample_rate(self, language: str) -> int:
        return self._resolve_voice(language).config.sample_rate

    def synthesize_stream(self, text: str, language: str) -> Iterator[AudioChunk]:
        voice = self._resolve_voice(language)
        for sentence in _split_sentences(text):
            yield from voice.synthesize(sentence)

    def _resolve_voice(self, language: str) -> PiperVoice:
        if language in self._voices:
            return self._voices[language]
        if not self._voices:
            raise RuntimeError("No Piper voices loaded — check voice.tts_voices in config")
        fallback_lang, fallback_voice = next(iter(self._voices.items()))
        logger.warning("tts_voice_missing_for_language", requested=language, using=fallback_lang)
        return fallback_voice


def _split_sentences(text: str) -> list[str]:
    return [s for s in _SENTENCE_SPLIT_RE.split(text.strip()) if s]
