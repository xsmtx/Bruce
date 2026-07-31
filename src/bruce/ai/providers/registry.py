"""Builds the active LLMProvider from config. Add a new backend by adding a branch here."""

from __future__ import annotations

from bruce.ai.providers.base import LLMProvider
from bruce.ai.providers.ollama_provider import OllamaProvider
from bruce.ai.providers.openai_compatible_provider import OpenAICompatibleProvider
from bruce.core.config import LLMConfig


def build_provider(config: LLMConfig) -> LLMProvider:
    if config.provider == "ollama":
        return OllamaProvider(
            base_url=config.base_url, model=config.model, keep_alive=config.keep_alive
        )
    if config.provider == "openai_compatible":
        return OpenAICompatibleProvider(
            base_url=config.base_url, model=config.model, api_key=config.api_key
        )
    raise ValueError(
        f"Unknown llm.provider {config.provider!r}. Expected 'ollama' or 'openai_compatible'."
    )
