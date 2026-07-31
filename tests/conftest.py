from __future__ import annotations

from collections.abc import AsyncIterator

import pytest

from bruce.ai.conversation import ConversationManager
from bruce.ai.providers.base import AssistantMessage, ChatMessage, LLMProvider
from bruce.automation.pending_actions import PendingActionManager
from bruce.core.config import PersonalityConfig
from bruce.core.events import EventBus
from bruce.memory.memory_manager import MemoryManager
from bruce.plugins.manager import PluginManager


class StubProvider(LLMProvider):
    """Deterministic fake provider: no network, no Ollama required."""

    def __init__(self, reply: str = "Hello!", tool_calls: list | None = None) -> None:
        self.reply = reply
        self.tool_calls = tool_calls or []
        self.received_messages: list[list[ChatMessage]] = []

    async def stream_chat(
        self, messages: list[ChatMessage], *, temperature: float = 0.7
    ) -> AsyncIterator[str]:
        self.received_messages.append(messages)
        for word in self.reply.split(" "):
            yield word + " "

    async def chat(
        self,
        messages: list[ChatMessage],
        *,
        temperature: float = 0.7,
        tools: list[dict] | None = None,
    ) -> AssistantMessage:
        self.received_messages.append(messages)
        return AssistantMessage(content=self.reply, tool_calls=list(self.tool_calls))

    async def list_models(self) -> list[str]:
        return ["stub-model"]


class QueuedStubProvider(LLMProvider):
    """Like StubProvider, but returns a DIFFERENT canned AssistantMessage on
    each successive `.chat()` call (popped from a queue) — for testing
    multi-round tool chaining, where StubProvider's single fixed response
    can't simulate "round 1 returns tool call A, round 2 (seeing A's result)
    returns tool call B, round 3 returns no more tool calls." Once the queue
    is exhausted, `.chat()` returns an AssistantMessage with empty
    `tool_calls` — modeling genuine termination, not repeating the last real
    call (which would hide bugs where a round runs more times than expected)."""

    def __init__(self, responses: list[AssistantMessage], final_reply: str = "Done.") -> None:
        self._responses = list(responses)
        self.final_reply = final_reply
        self.received_messages: list[list[ChatMessage]] = []
        self.chat_call_count = 0

    async def stream_chat(
        self, messages: list[ChatMessage], *, temperature: float = 0.7
    ) -> AsyncIterator[str]:
        self.received_messages.append(messages)
        for word in self.final_reply.split(" "):
            yield word + " "

    async def chat(
        self,
        messages: list[ChatMessage],
        *,
        temperature: float = 0.7,
        tools: list[dict] | None = None,
    ) -> AssistantMessage:
        self.received_messages.append(messages)
        self.chat_call_count += 1
        if self._responses:
            return self._responses.pop(0)
        return AssistantMessage(content="", tool_calls=[])

    async def list_models(self) -> list[str]:
        return ["stub-model"]


class FakeVectorStore:
    """In-memory stand-in for VectorStore; avoids requiring a live Ollama embedding model.
    Doesn't do real similarity ranking — `query` just returns insertion order — so it's
    only useful for tests exercising storage plumbing (does upsert/delete happen
    correctly), not ranking quality."""

    def __init__(self, *args, **kwargs) -> None:
        self._items: dict[str, dict] = {}

    def add(self, vector_id: str, text: str, metadata: dict) -> None:
        self._items[vector_id] = {"text": text, "metadata": metadata}

    def upsert(self, vector_id: str, text: str, metadata: dict) -> None:
        self._items[vector_id] = {"text": text, "metadata": metadata}

    def query(self, text: str, n_results: int = 6) -> list[dict]:
        return [
            {"id": vid, "text": item["text"], "metadata": item["metadata"], "distance": 0.0}
            for vid, item in list(self._items.items())[:n_results]
        ]

    def delete(self, vector_id: str) -> None:
        self._items.pop(vector_id, None)

    def delete_where(self, metadata_filter: dict) -> None:
        matching = [
            vid
            for vid, item in self._items.items()
            if all(item["metadata"].get(k) == v for k, v in metadata_filter.items())
        ]
        for vid in matching:
            self._items.pop(vid, None)


@pytest.fixture
def stub_provider() -> StubProvider:
    return StubProvider()


@pytest.fixture
def make_stub_provider():
    def _make(reply: str = "Hello!", tool_calls: list | None = None) -> StubProvider:
        return StubProvider(reply=reply, tool_calls=tool_calls)

    return _make


@pytest.fixture
def make_queued_stub_provider():
    def _make(responses: list[AssistantMessage], final_reply: str = "Done.") -> QueuedStubProvider:
        return QueuedStubProvider(responses=responses, final_reply=final_reply)

    return _make


@pytest.fixture
def fake_vector_store() -> FakeVectorStore:
    return FakeVectorStore()


@pytest.fixture
def sqlite_store(tmp_path):
    from bruce.memory.store import SqliteStore

    db_path = tmp_path / "test.db"
    return SqliteStore(f"sqlite:///{db_path.as_posix()}")


@pytest.fixture
def event_collector():
    """Collects published events on a fresh EventBus for assertions."""
    bus = EventBus()
    events: list[tuple[str, dict]] = []

    async def _sink(event) -> None:
        events.append((event.topic, event.payload))

    for topic in [
        "voice.state_changed",
        "voice.wake_detected",
        "voice.utterance_transcribed",
        "voice.speaking_interrupted",
        "conversation.pending_actions",
        "automation.action_resolved",
    ]:
        bus.subscribe(topic, _sink)
    return bus, events


@pytest.fixture
def pending_actions(sqlite_store, event_collector):
    bus, _ = event_collector
    return PendingActionManager(sqlite_store, PluginManager(enabled=[]), bus)


@pytest.fixture
def tool_call_history(sqlite_store):
    from bruce.skills.history import ToolCallHistory

    return ToolCallHistory(sqlite_store)


@pytest.fixture
def conversation_manager(
    sqlite_store,
    fake_vector_store,
    make_stub_provider,
    event_collector,
    pending_actions,
    tool_call_history,
):
    bus, _ = event_collector
    provider = make_stub_provider(reply="Hi there friend")
    memory = MemoryManager(sqlite_store, fake_vector_store, provider)
    plugins = PluginManager(enabled=[])
    return ConversationManager(
        provider=provider,
        memory=memory,
        sqlite=sqlite_store,
        personality_config=PersonalityConfig(base_traits=[], language_policy=""),
        plugins=plugins,
        pending_actions=pending_actions,
        event_bus=bus,
        tool_call_history=tool_call_history,
    )
