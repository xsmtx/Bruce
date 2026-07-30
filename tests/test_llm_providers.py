from __future__ import annotations

import pytest

from bruce.ai.providers.base import ChatMessage, ToolCallRequest
from bruce.ai.providers.ollama_provider import OllamaProvider
from bruce.ai.providers.openai_compatible_provider import OpenAICompatibleProvider
from bruce.ai.providers.registry import build_provider
from bruce.core.config import LLMConfig


def test_registry_builds_ollama_provider():
    provider = build_provider(LLMConfig(provider="ollama", base_url="http://x", model="m"))
    assert isinstance(provider, OllamaProvider)


def test_registry_builds_openai_compatible_provider():
    provider = build_provider(
        LLMConfig(provider="openai_compatible", base_url="http://x", model="m")
    )
    assert isinstance(provider, OpenAICompatibleProvider)


def test_registry_rejects_unknown_provider():
    with pytest.raises(ValueError, match="Unknown llm.provider"):
        build_provider(LLMConfig(provider="nope", base_url="http://x", model="m"))


def test_ollama_message_conversion_includes_tool_calls():
    provider = OllamaProvider(base_url="http://x", model="m")
    messages = [
        ChatMessage(role="user", content="what time is it?"),
        ChatMessage(
            role="assistant",
            content="",
            tool_calls=[ToolCallRequest(id="0", name="get_current_datetime", arguments={})],
        ),
        ChatMessage(role="tool", content="Monday", tool_call_id="0", name="get_current_datetime"),
    ]
    converted = provider._to_ollama_messages(messages)
    assert converted[1]["tool_calls"][0]["function"]["name"] == "get_current_datetime"
    assert converted[2]["name"] == "get_current_datetime"


def test_openai_message_conversion_includes_tool_call_id():
    provider = OpenAICompatibleProvider(base_url="http://x", model="m")
    messages = [
        ChatMessage(
            role="assistant",
            content="",
            tool_calls=[ToolCallRequest(id="call_1", name="get_current_datetime", arguments={})],
        ),
        ChatMessage(
            role="tool", content="Monday", tool_call_id="call_1", name="get_current_datetime"
        ),
    ]
    converted = provider._to_openai_messages(messages)
    assert converted[0]["tool_calls"][0]["id"] == "call_1"
    assert converted[1]["tool_call_id"] == "call_1"
