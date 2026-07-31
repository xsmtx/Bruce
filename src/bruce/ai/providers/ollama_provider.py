"""Ollama backend using the native `ollama` async client."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import ollama

from bruce.ai.providers.base import AssistantMessage, ChatMessage, LLMProvider, ToolCallRequest
from bruce.core.logging import get_logger

logger = get_logger(__name__)


class OllamaProvider(LLMProvider):
    def __init__(self, base_url: str, model: str, keep_alive: str = "30m") -> None:
        self.model = model
        self._client = ollama.AsyncClient(host=base_url)
        self._keep_alive = keep_alive

    def _to_ollama_messages(self, messages: list[ChatMessage]) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for m in messages:
            entry: dict[str, Any] = {"role": m.role, "content": m.content}
            if m.images:
                entry["images"] = m.images
            if m.tool_calls:
                entry["tool_calls"] = [
                    {"function": {"name": tc.name, "arguments": tc.arguments}}
                    for tc in m.tool_calls
                ]
            if m.role == "tool" and m.name:
                entry["name"] = m.name
            result.append(entry)
        return result

    async def stream_chat(
        self,
        messages: list[ChatMessage],
        *,
        temperature: float = 0.7,
    ) -> AsyncIterator[str]:
        stream = await self._client.chat(
            model=self.model,
            messages=self._to_ollama_messages(messages),
            options={"temperature": temperature},
            stream=True,
            keep_alive=self._keep_alive,
        )
        async for chunk in stream:
            content = chunk.get("message", {}).get("content", "")
            if content:
                yield content

    async def chat(
        self,
        messages: list[ChatMessage],
        *,
        temperature: float = 0.7,
        tools: list[dict[str, Any]] | None = None,
    ) -> AssistantMessage:
        response = await self._client.chat(
            model=self.model,
            messages=self._to_ollama_messages(messages),
            options={"temperature": temperature},
            tools=tools,
            stream=False,
            keep_alive=self._keep_alive,
        )
        message = response.get("message", {})
        raw_tool_calls = message.get("tool_calls") or []
        tool_calls = [
            ToolCallRequest(
                id=str(i),
                name=tc["function"]["name"],
                arguments=dict(tc["function"].get("arguments") or {}),
            )
            for i, tc in enumerate(raw_tool_calls)
        ]
        return AssistantMessage(content=message.get("content", ""), tool_calls=tool_calls)

    async def list_models(self) -> list[str]:
        result = await self._client.list()
        return [m["model"] for m in result.get("models", [])]
