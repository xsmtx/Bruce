"""Provider-agnostic LLM interface.

Any backend (Ollama, LM Studio, vLLM, other OpenAI-compatible APIs) implements
this ABC. `registry.py` picks the concrete class from config, so switching
models or backends is a config edit, never a code change.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Literal

Role = Literal["system", "user", "assistant", "tool"]


@dataclass
class ToolCallRequest:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass
class ChatMessage:
    role: Role
    content: str
    tool_calls: list[ToolCallRequest] | None = None  # set on assistant messages proposing calls
    tool_call_id: str | None = None  # set on role="tool" messages: which call this answers
    name: str | None = None  # set on role="tool" messages: the tool's name
    images: list[bytes] | None = None  # raw image bytes; only OllamaProvider forwards these


@dataclass
class AssistantMessage:
    content: str
    tool_calls: list[ToolCallRequest] = field(default_factory=list)


class LLMProvider(ABC):
    """Async interface every local-LLM backend implements."""

    @abstractmethod
    async def stream_chat(
        self,
        messages: list[ChatMessage],
        *,
        temperature: float = 0.7,
    ) -> AsyncIterator[str]:
        """Yield response text incrementally as it is generated."""
        raise NotImplementedError
        yield ""  # pragma: no cover - makes this an async generator for type checkers

    @abstractmethod
    async def chat(
        self,
        messages: list[ChatMessage],
        *,
        temperature: float = 0.7,
        tools: list[dict[str, Any]] | None = None,
    ) -> AssistantMessage:
        """Return one full response, including any tool calls the model requests.

        Used both for the classification/judge prompts (which never pass tools)
        and for the first pass of a tool-enabled turn (which does).
        """
        raise NotImplementedError

    @abstractmethod
    async def list_models(self) -> list[str]:
        raise NotImplementedError
