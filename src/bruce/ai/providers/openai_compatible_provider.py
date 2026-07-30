"""OpenAI-compatible backend.

Covers LM Studio, vLLM's OpenAI server, and any other OpenAI-compatible
endpoint (including Ollama's own /v1 shim, if ever preferred over the native
client) by pointing the official `openai` SDK at a configurable base_url.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

from openai import AsyncOpenAI

from bruce.ai.providers.base import AssistantMessage, ChatMessage, LLMProvider, ToolCallRequest
from bruce.core.logging import get_logger

logger = get_logger(__name__)


class OpenAICompatibleProvider(LLMProvider):
    def __init__(self, base_url: str, model: str, api_key: str = "not-needed") -> None:
        self.model = model
        self._client = AsyncOpenAI(base_url=base_url, api_key=api_key)

    def _to_openai_messages(self, messages: list[ChatMessage]) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for m in messages:
            entry: dict[str, Any] = {"role": m.role, "content": m.content}
            if m.tool_calls:
                entry["tool_calls"] = [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {"name": tc.name, "arguments": json.dumps(tc.arguments)},
                    }
                    for tc in m.tool_calls
                ]
            if m.role == "tool":
                entry["tool_call_id"] = m.tool_call_id
            result.append(entry)
        return result

    async def stream_chat(
        self,
        messages: list[ChatMessage],
        *,
        temperature: float = 0.7,
    ) -> AsyncIterator[str]:
        stream = await self._client.chat.completions.create(
            model=self.model,
            messages=self._to_openai_messages(messages),
            temperature=temperature,
            stream=True,
        )
        async for chunk in stream:
            delta = chunk.choices[0].delta.content if chunk.choices else None
            if delta:
                yield delta

    async def chat(
        self,
        messages: list[ChatMessage],
        *,
        temperature: float = 0.7,
        tools: list[dict[str, Any]] | None = None,
    ) -> AssistantMessage:
        response = await self._client.chat.completions.create(
            model=self.model,
            messages=self._to_openai_messages(messages),
            temperature=temperature,
            tools=tools,
            stream=False,
        )
        message = response.choices[0].message
        raw_tool_calls = message.tool_calls or []
        tool_calls = [
            ToolCallRequest(
                id=tc.id,
                name=tc.function.name,
                arguments=json.loads(tc.function.arguments or "{}"),
            )
            for tc in raw_tool_calls
        ]
        return AssistantMessage(content=message.content or "", tool_calls=tool_calls)

    async def list_models(self) -> list[str]:
        result = await self._client.models.list()
        return [m.id for m in result.data]
