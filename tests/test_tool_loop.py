"""Regression tests for `ai/tool_loop.py`'s extraction out of
`ConversationManager` — specifically the two behaviors a naive extraction
would silently drop: the "no wasted second LLM call" optimization when
round 0 needs no tools (`immediate_reply`), and the `deferred` flag a
caller wrapping this loop in its own outer loop (the Coordinator's Reviewer
rounds) needs to stop immediately on a pending confirmation.
"""

from __future__ import annotations

import pytest

from bruce.ai.conversation import ConversationManager
from bruce.ai.providers.base import AssistantMessage, ChatMessage, ToolCallRequest
from bruce.ai.tool_loop import run_tool_loop
from bruce.automation.pending_actions import PendingActionManager
from bruce.core.config import PersonalityConfig
from bruce.core.events import EventBus
from bruce.memory.memory_manager import MemoryManager
from bruce.plugins.manager import PluginManager
from bruce.skills.history import ToolCallHistory


@pytest.fixture
async def plugin_manager():
    manager = PluginManager(enabled=["datetime", "file_ops", "desktop"])
    await manager.load_enabled()
    return manager


async def test_run_tool_loop_sets_immediate_reply_when_round_zero_needs_no_tools(
    sqlite_store, plugin_manager, make_queued_stub_provider
):
    provider = make_queued_stub_provider(
        responses=[AssistantMessage(content="Hello there!", tool_calls=[])]
    )
    pending = PendingActionManager(sqlite_store, plugin_manager, EventBus())
    messages = [ChatMessage(role="user", content="hi")]

    result = await run_tool_loop(
        provider=provider,
        plugins=plugin_manager,
        pending_actions=pending,
        event_bus=EventBus(),
        tool_call_history=ToolCallHistory(sqlite_store),
        session_id="s1",
        messages=messages,
        tools=plugin_manager.tool_specs(),
        temperature=0.7,
        max_rounds=5,
    )

    assert result.immediate_reply == "Hello there!"
    assert result.deferred is False
    assert result.hit_round_cap is False
    assert provider.chat_call_count == 1


async def test_run_tool_loop_sets_deferred_on_confirmation_needed(
    sqlite_store, plugin_manager, make_queued_stub_provider, tmp_path
):
    scratch = tmp_path / "scratch.txt"
    scratch.write_text("do not delete")

    provider = make_queued_stub_provider(
        responses=[
            AssistantMessage(
                content="",
                tool_calls=[
                    ToolCallRequest(id="0", name="delete_file", arguments={"path": str(scratch)})
                ],
            )
        ]
    )
    pending = PendingActionManager(sqlite_store, plugin_manager, EventBus())
    history = ToolCallHistory(sqlite_store)
    messages = [ChatMessage(role="user", content="delete the scratch file")]

    result = await run_tool_loop(
        provider=provider,
        plugins=plugin_manager,
        pending_actions=pending,
        event_bus=EventBus(),
        tool_call_history=history,
        session_id="s1",
        messages=messages,
        tools=plugin_manager.tool_specs(),
        temperature=0.7,
        max_rounds=5,
    )

    assert result.deferred is True
    assert result.immediate_reply is None
    assert scratch.exists()  # not deleted — only deferred
    assert len(pending.list_pending("s1")) == 1

    logged = history.list_recent()
    assert len(logged) == 1
    assert logged[0]["tool_name"] == "delete_file"
    assert logged[0]["required_confirmation"] is True


async def test_immediately_executed_tool_call_is_recorded_in_history(
    sqlite_store, plugin_manager, make_queued_stub_provider
):
    provider = make_queued_stub_provider(
        responses=[
            AssistantMessage(
                content="",
                tool_calls=[ToolCallRequest(id="0", name="get_current_datetime", arguments={})],
            ),
            AssistantMessage(content="It's now.", tool_calls=[]),
        ]
    )
    pending = PendingActionManager(sqlite_store, plugin_manager, EventBus())
    history = ToolCallHistory(sqlite_store)
    messages = [ChatMessage(role="user", content="what time is it")]

    await run_tool_loop(
        provider=provider,
        plugins=plugin_manager,
        pending_actions=pending,
        event_bus=EventBus(),
        tool_call_history=history,
        session_id="s1",
        messages=messages,
        tools=plugin_manager.tool_specs(),
        temperature=0.7,
        max_rounds=5,
    )

    logged = history.list_recent()
    assert len(logged) == 1
    assert logged[0]["tool_name"] == "get_current_datetime"
    assert logged[0]["required_confirmation"] is False


async def test_conversation_manager_skips_second_llm_call_when_no_tools_needed(
    sqlite_store, fake_vector_store, make_queued_stub_provider, make_stub_provider, plugin_manager
):
    """ConversationManager-level regression for the optimization
    `docs/ARCHITECTURE.md` documents as "no wasted second LLM call": if the
    naive extraction dropped `immediate_reply`, this would call
    `provider.chat` once AND `provider.stream_chat` once (2 total calls)
    instead of just `chat` once."""
    bus = EventBus()
    pending = PendingActionManager(sqlite_store, plugin_manager, bus)
    provider = make_queued_stub_provider(
        responses=[AssistantMessage(content="Hi there friend", tool_calls=[])]
    )
    memory = MemoryManager(sqlite_store, fake_vector_store, make_stub_provider())
    conversation = ConversationManager(
        provider=provider,
        memory=memory,
        sqlite=sqlite_store,
        personality_config=PersonalityConfig(base_traits=[], language_policy=""),
        plugins=plugin_manager,
        pending_actions=pending,
        event_bus=bus,
        tool_call_history=ToolCallHistory(sqlite_store),
    )

    chunks = [c async for c in conversation.stream_reply("s1", "hi")]

    assert "".join(chunks) == "Hi there friend"
    assert provider.chat_call_count == 1
    assert len(provider.received_messages) == 1  # stream_chat never called


async def test_deferred_confirmation_produces_a_final_reply_not_nothing(
    sqlite_store,
    fake_vector_store,
    make_queued_stub_provider,
    make_stub_provider,
    plugin_manager,
    tmp_path,
):
    scratch = tmp_path / "scratch.txt"
    scratch.write_text("do not delete")

    bus = EventBus()
    pending = PendingActionManager(sqlite_store, plugin_manager, bus)
    provider = make_queued_stub_provider(
        responses=[
            AssistantMessage(
                content="",
                tool_calls=[
                    ToolCallRequest(id="0", name="delete_file", arguments={"path": str(scratch)})
                ],
            )
        ],
        final_reply="Waiting for your approval to delete the file.",
    )
    memory = MemoryManager(sqlite_store, fake_vector_store, make_stub_provider())
    conversation = ConversationManager(
        provider=provider,
        memory=memory,
        sqlite=sqlite_store,
        personality_config=PersonalityConfig(base_traits=[], language_policy=""),
        plugins=plugin_manager,
        pending_actions=pending,
        event_bus=bus,
        tool_call_history=ToolCallHistory(sqlite_store),
    )

    chunks = [c async for c in conversation.stream_reply("s1", "delete the scratch file")]

    assert "".join(chunks)  # the deferred path still produces a reply
    assert scratch.exists()
    assert len(pending.list_pending("s1")) == 1
