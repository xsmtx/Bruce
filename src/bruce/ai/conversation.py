"""Orchestrates one chat turn: build context, run tools if requested (chaining
up to `_MAX_TOOL_CHAIN_ROUNDS` rounds via `ai/tool_loop.py`), stream the final
answer, persist memory.

If an `AgentCoordinator` is configured and decides a turn needs multi-step
planning/coding/review, the turn is delegated to it instead of the single-
round tool loop below — see `agents/coordinator.py`. A Coordinator failure
falls back to this module's own tool loop, so a broken multi-agent pipeline
never leaves a turn with no reply at all.

Chaining stops (no further automatic rounds) the instant any tool call in a
round requires confirmation (`SafetyLevel.requires_confirmation`) — deferred
via `PendingActionManager`, same as a single-round turn always did — but the
turn still falls through to one final `stream_chat()` call afterward, same
as before, so the model can tell the user what it's waiting on. There is
deliberately no mechanism to resume a chain after a human later
approves/denies: `PendingActionManager.approve()` just executes that one call
directly, it doesn't replay a saved plan. A user saying "go ahead" afterward
is a new turn; the model re-reads history (which now includes whatever was
already gathered) and decides fresh — the same "no interrupted-state resume"
choice `voice/pipeline.py` already makes for barge-in.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import TYPE_CHECKING

from bruce.ai.personality import build_system_prompt
from bruce.ai.providers.base import ChatMessage, LLMProvider
from bruce.ai.tool_loop import _recover_tool_call_from_text, run_tool_loop
from bruce.automation.pending_actions import PendingActionManager
from bruce.core.config import PersonalityConfig
from bruce.core.events import EventBus
from bruce.core.logging import get_logger
from bruce.memory.memory_manager import MemoryManager
from bruce.memory.store import SqliteStore
from bruce.plugins.manager import PluginManager
from bruce.skills.history import ToolCallHistory

if TYPE_CHECKING:
    from bruce.agents.coordinator import AgentCoordinator

logger = get_logger(__name__)

_MAX_TOOL_CHAIN_ROUNDS = 5  # bounded, not open-ended — see module docstring

__all__ = ["ConversationManager", "_MAX_TOOL_CHAIN_ROUNDS", "_recover_tool_call_from_text"]


class ConversationManager:
    def __init__(
        self,
        provider: LLMProvider,
        memory: MemoryManager,
        sqlite: SqliteStore,
        personality_config: PersonalityConfig,
        plugins: PluginManager,
        pending_actions: PendingActionManager,
        event_bus: EventBus,
        tool_call_history: ToolCallHistory,
        temperature: float = 0.7,
        coordinator: AgentCoordinator | None = None,
    ) -> None:
        self._provider = provider
        self._memory = memory
        self._sqlite = sqlite
        self._personality_config = personality_config
        self._plugins = plugins
        self._pending_actions = pending_actions
        self._tool_call_history = tool_call_history
        self._events = event_bus
        self._temperature = temperature
        self._coordinator = coordinator

    async def stream_reply(self, session_id: str, user_text: str) -> AsyncIterator[str]:
        relevant_facts = self._memory.retrieve_relevant_facts(user_text)
        system_prompt = build_system_prompt(self._sqlite, self._personality_config, relevant_facts)
        history = self._memory.get_recent_turns(session_id)

        messages = [ChatMessage(role="system", content=system_prompt), *history]
        messages.append(ChatMessage(role="user", content=user_text))

        self._memory.record_turn(session_id, "user", user_text)
        await self._events.publish(
            "conversation.user_turn", {"session_id": session_id, "text": user_text}
        )

        if self._coordinator is not None:
            try:
                if await self._coordinator.should_handle(user_text):
                    chunks: list[str] = []
                    async for chunk in self._coordinator.run(session_id, user_text, messages):
                        chunks.append(chunk)
                        yield chunk
                    await self._finish_turn(session_id, user_text, "".join(chunks))
                    return
            except Exception:
                logger.exception("agent_coordinator_failed", session_id=session_id)
                # Falls through to the single-agent path below — a broken
                # Coordinator degrades to today's behavior, never produces
                # no reply at all.

        tools = self._plugins.tool_specs()
        result = await run_tool_loop(
            provider=self._provider,
            plugins=self._plugins,
            pending_actions=self._pending_actions,
            event_bus=self._events,
            tool_call_history=self._tool_call_history,
            session_id=session_id,
            messages=messages,
            tools=tools,
            temperature=self._temperature,
            max_rounds=_MAX_TOOL_CHAIN_ROUNDS,
        )

        if result.immediate_reply is not None:
            yield result.immediate_reply
            await self._finish_turn(session_id, user_text, result.immediate_reply)
            return

        chunks = []
        async for chunk in self._provider.stream_chat(
            result.messages, temperature=self._temperature
        ):
            chunks.append(chunk)
            yield chunk

        full_reply = "".join(chunks)
        await self._finish_turn(session_id, user_text, full_reply)

    async def _finish_turn(self, session_id: str, user_text: str, full_reply: str) -> None:
        self._memory.record_turn(session_id, "assistant", full_reply)
        await self._events.publish(
            "conversation.assistant_turn", {"session_id": session_id, "text": full_reply}
        )
        await self._memory.consider_for_storage(session_id, user_text, full_reply)
