"""Builds an AgentCoordinator from config.

Kept separate from `main.py`'s `build_container`, mirroring
`vision/factory.py`. Unlike Voice/Vision/FileIndex loops, `AgentCoordinator`
has no `start()`/`stop()` background lifecycle — it does nothing between
turns — so it needs no `lifespan()` involvement, only construction.
"""

from __future__ import annotations

from bruce.agents.coordinator import AgentCoordinator
from bruce.ai.providers.base import LLMProvider
from bruce.automation.pending_actions import PendingActionManager
from bruce.core.config import Settings
from bruce.core.events import EventBus
from bruce.plugins.manager import PluginManager
from bruce.skills.history import ToolCallHistory


def build_agent_coordinator(
    settings: Settings,
    provider: LLMProvider,
    plugins: PluginManager,
    pending_actions: PendingActionManager,
    event_bus: EventBus,
    tool_call_history: ToolCallHistory,
) -> AgentCoordinator | None:
    if not settings.agents.enabled:
        return None
    return AgentCoordinator(
        provider=provider,
        plugins=plugins,
        pending_actions=pending_actions,
        event_bus=event_bus,
        tool_call_history=tool_call_history,
        temperature=settings.llm.temperature,
        max_review_rounds=settings.agents.max_review_rounds,
    )
