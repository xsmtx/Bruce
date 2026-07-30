"""Plugin interface. Each plugin exposes a set of LLM-callable tools.

Plugins are isolated by contract, not process, in Phase 1: `PluginManager`
catches and contains any exception a plugin raises so one broken plugin can't
take down the assistant. Process-level sandboxing is a documented Phase 2+
hardening step (see docs/ROADMAP.md) that wraps this same interface.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from bruce.automation.safety import SafetyLevel


@dataclass
class ToolSpec:
    """An LLM-callable tool: OpenAI/Ollama-style function-calling schema + the handler."""

    name: str
    description: str
    parameters: dict[str, Any]  # JSON schema for the tool's arguments
    handler: Callable[..., Awaitable[str]]
    safety_level: SafetyLevel = field(default=SafetyLevel.READ_ONLY)

    def as_llm_tool(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


class Plugin(ABC):
    name: str
    description: str

    @abstractmethod
    def tools(self) -> list[ToolSpec]:
        """Return the tools this plugin contributes."""
        raise NotImplementedError

    async def on_load(self) -> None:
        """Optional lifecycle hook, called once when the plugin is enabled."""

    async def on_unload(self) -> None:
        """Optional lifecycle hook, called once when the plugin is disabled."""
