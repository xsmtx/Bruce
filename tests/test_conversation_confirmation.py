"""Confirms ConversationManager's confirmation gating: HIGH/MEDIUM+ tool
calls must not execute immediately and must produce a PendingAction instead;
READ_ONLY/LOW tool calls must still execute exactly as before (Phase 1
behavior, unaffected by this change). Also covers the bounded multi-round
tool-chain loop (Phase 5 slice 1): chaining across rounds, halting
automatic chaining the instant a round needs confirmation, and the
round-cap synthetic message."""

from __future__ import annotations

import json

import pytest

from bruce.ai.conversation import (
    _MAX_TOOL_CHAIN_ROUNDS,
    ConversationManager,
    _recover_tool_call_from_text,
)
from bruce.ai.providers.base import AssistantMessage, ToolCallRequest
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


@pytest.fixture
def pending_actions(sqlite_store, plugin_manager):
    return PendingActionManager(sqlite_store, plugin_manager, EventBus())


@pytest.fixture
def tool_call_history(sqlite_store):
    return ToolCallHistory(sqlite_store)


def _make_conversation(
    sqlite_store,
    fake_vector_store,
    make_stub_provider,
    plugin_manager,
    pending_actions,
    tool_calls,
    bus,
):
    provider = make_stub_provider(reply="Hello!", tool_calls=tool_calls)
    memory = MemoryManager(sqlite_store, fake_vector_store, provider)
    return ConversationManager(
        provider=provider,
        memory=memory,
        sqlite=sqlite_store,
        personality_config=PersonalityConfig(base_traits=[], language_policy=""),
        plugins=plugin_manager,
        pending_actions=pending_actions,
        event_bus=bus,
        tool_call_history=ToolCallHistory(sqlite_store),
    ), provider


async def test_high_risk_tool_call_defers_instead_of_executing(
    sqlite_store, fake_vector_store, make_stub_provider, plugin_manager, tmp_path
):
    scratch_file = tmp_path / "scratch.txt"
    scratch_file.write_text("do not delete me yet")

    bus = EventBus()
    pending = PendingActionManager(sqlite_store, plugin_manager, bus)
    events: list[tuple[str, dict]] = []
    bus.subscribe("conversation.pending_actions", lambda e: events.append((e.topic, e.payload)))

    conversation, _ = _make_conversation(
        sqlite_store,
        fake_vector_store,
        make_stub_provider,
        plugin_manager,
        pending,
        tool_calls=[
            ToolCallRequest(id="0", name="delete_file", arguments={"path": str(scratch_file)})
        ],
        bus=bus,
    )

    chunks = [c async for c in conversation.stream_reply("s1", "delete the scratch file")]
    assert "".join(chunks)  # a reply was still produced

    # The file must NOT have been deleted — only a pending action was created.
    assert scratch_file.exists()
    pending_list = pending.list_pending("s1")
    assert len(pending_list) == 1
    assert pending_list[0]["tool_name"] == "delete_file"

    assert len(events) == 1
    assert events[0][1]["actions"][0]["tool_name"] == "delete_file"


async def test_read_only_tool_call_still_executes_immediately(
    sqlite_store, fake_vector_store, make_queued_stub_provider, make_stub_provider, plugin_manager
):
    """Uses QueuedStubProvider (not StubProvider): under the new bounded
    tool-chain loop, a stateless stub that always returns the same
    READ_ONLY tool call would keep the loop running for all
    _MAX_TOOL_CHAIN_ROUNDS rounds instead of stopping after one — this
    proves the tool is called exactly once when the model decides it's done
    after that single call, not that the loop can't run further."""
    bus = EventBus()
    pending = PendingActionManager(sqlite_store, plugin_manager, bus)
    tool_call_events: list[dict] = []
    bus.subscribe("conversation.tool_call", lambda e: tool_call_events.append(e.payload))

    provider = make_queued_stub_provider(
        responses=[
            AssistantMessage(
                content="checking",
                tool_calls=[ToolCallRequest(id="0", name="get_current_datetime", arguments={})],
            ),
            AssistantMessage(content="It's now.", tool_calls=[]),
        ]
    )
    # A separate, stateless classifier provider — QueuedStubProvider's queue
    # is meant for the conversation loop's own rounds only; sharing it with
    # the memory classifier's own .chat() call would silently consume a
    # queued response meant for a tool-chain round.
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

    chunks = [c async for c in conversation.stream_reply("s1", "what time is it")]
    assert "".join(chunks)

    assert pending.list_pending("s1") == []  # nothing deferred
    assert len(tool_call_events) == 1
    assert tool_call_events[0]["tool"] == "get_current_datetime"


async def test_recovers_a_tool_call_printed_as_json_text(
    sqlite_store, fake_vector_store, make_stub_provider, plugin_manager, tmp_path
):
    """Reproduces a real, observed failure mode: qwen2.5-coder:14b via Ollama
    doesn't populate structured tool_calls and instead prints the call as a
    JSON object in the message content (verified directly against Ollama's
    raw API, not a hypothetical). Without this recovery, the deletion would
    be silently narrated as the model's own text instead of ever reaching
    the confirmation gate."""
    scratch_file = tmp_path / "scratch.txt"
    scratch_file.write_text("still here")

    bus = EventBus()
    pending = PendingActionManager(sqlite_store, plugin_manager, bus)
    raw_json_reply = json.dumps({"name": "delete_file", "arguments": {"path": str(scratch_file)}})

    provider = make_stub_provider(reply=raw_json_reply, tool_calls=None)
    memory = MemoryManager(sqlite_store, fake_vector_store, provider)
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
    assert "".join(chunks)

    assert scratch_file.exists()
    pending_list = pending.list_pending("s1")
    assert len(pending_list) == 1
    assert pending_list[0]["tool_name"] == "delete_file"


async def test_recovers_a_tool_call_wrapped_in_a_json_code_fence(
    sqlite_store, fake_vector_store, make_stub_provider, plugin_manager, tmp_path
):
    """Same underlying bug as the raw-JSON case above, but a different shape
    observed live from the same model: ```json ... ``` fenced instead of bare
    JSON. Before fixing _recover_tool_call_from_text to strip fences, this
    variant fell through silently — no pending action, no execution (safe),
    but the user saw raw JSON instead of a confirmation prompt."""
    scratch_file = tmp_path / "scratch2.txt"
    scratch_file.write_text("still here")

    bus = EventBus()
    pending = PendingActionManager(sqlite_store, plugin_manager, bus)
    fenced_reply = (
        "```json\n"
        + json.dumps({"name": "delete_file", "arguments": {"path": str(scratch_file)}})
        + "\n```"
    )

    provider = make_stub_provider(reply=fenced_reply, tool_calls=None)
    memory = MemoryManager(sqlite_store, fake_vector_store, provider)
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
    assert "".join(chunks)

    assert scratch_file.exists()
    pending_list = pending.list_pending("s1")
    assert len(pending_list) == 1
    assert pending_list[0]["tool_name"] == "delete_file"


def test_recover_tool_call_ignores_plain_text_replies(plugin_manager):
    assert _recover_tool_call_from_text("Sure, I can help with that!", plugin_manager) == []


def test_recover_tool_call_ignores_json_for_an_unknown_tool(plugin_manager):
    text = json.dumps({"name": "not_a_real_tool", "arguments": {}})
    assert _recover_tool_call_from_text(text, plugin_manager) == []


def test_recover_tool_call_ignores_malformed_json(plugin_manager):
    assert _recover_tool_call_from_text("{not valid json", plugin_manager) == []


def test_recover_tool_call_parses_a_real_tool_call(plugin_manager):
    text = json.dumps({"name": "delete_file", "arguments": {"path": "x.txt"}})
    result = _recover_tool_call_from_text(text, plugin_manager)
    assert len(result) == 1
    assert result[0].name == "delete_file"
    assert result[0].arguments == {"path": "x.txt"}


def test_recover_tool_call_handles_multiple_fenced_blocks_with_prose(plugin_manager):
    """Reproduces a real, live-observed multi-tool-call failure mode:
    qwen2.5-coder:14b answering a two-part request with prose narration
    interleaved between two separate ```json fenced blocks, rather than
    populating structured tool_calls for either. Without scanning every
    fenced block independently, only the first (or neither) call would be
    recovered."""
    text = (
        "To get the current system volume and list all visible windows, "
        "I'll run two separate commands.\n\n"
        "First, to get the system volume:\n"
        "```json\n"
        '{\n  "name": "get_volume",\n  "arguments": {}\n}\n'
        "```\n\n"
        "Then, to list all visible windows:\n"
        "```json\n"
        '{\n  "name": "list_windows",\n  "arguments": {}\n}\n'
        "```"
    )

    result = _recover_tool_call_from_text(text, plugin_manager)

    assert [c.name for c in result] == ["get_volume", "list_windows"]
    assert all(c.arguments == {} for c in result)


def test_recover_tool_call_handles_concatenated_bare_json_objects(plugin_manager):
    """A fourth real, live-observed shape: two bare JSON objects back to back
    with no fences and no separator beyond whitespace at all. Confirms the
    general JSON-object scanner (not shape-specific pattern matching)
    recovers both."""
    text = (
        '{\n    "name": "set_volume",\n    "arguments": {\n        "level": 30\n    }\n}'
        "\n\n"
        '{\n    "name": "get_volume",\n    "arguments": {}\n}'
    )

    result = _recover_tool_call_from_text(text, plugin_manager)

    assert [c.name for c in result] == ["set_volume", "get_volume"]
    assert result[0].arguments == {"level": 30}
    assert result[1].arguments == {}


def test_recover_tool_call_finds_json_embedded_in_prose_without_fences(plugin_manager):
    """The scanner should also find JSON that appears mid-sentence with no
    fences at all, not just at the very start of the message — a plausible
    fifth variant given how inconsistent this model's formatting has been,
    even though it hasn't been observed live yet."""
    text = 'Sure, I will do that now: {"name": "get_volume", "arguments": {}} right away.'

    result = _recover_tool_call_from_text(text, plugin_manager)

    assert [c.name for c in result] == ["get_volume"]


async def test_mixed_batch_executes_read_only_and_defers_high_risk(
    sqlite_store, fake_vector_store, make_stub_provider, plugin_manager, tmp_path
):
    scratch_dir = tmp_path / "to_delete"
    scratch_dir.mkdir()

    bus = EventBus()
    pending = PendingActionManager(sqlite_store, plugin_manager, bus)
    tool_call_events: list[dict] = []
    bus.subscribe("conversation.tool_call", lambda e: tool_call_events.append(e.payload))

    conversation, _ = _make_conversation(
        sqlite_store,
        fake_vector_store,
        make_stub_provider,
        plugin_manager,
        pending,
        tool_calls=[
            ToolCallRequest(id="0", name="get_current_datetime", arguments={}),
            ToolCallRequest(id="1", name="delete_directory", arguments={"path": str(scratch_dir)}),
        ],
        bus=bus,
    )

    chunks = [c async for c in conversation.stream_reply("s1", "what time is it, then clean up")]
    assert "".join(chunks)

    assert scratch_dir.exists()  # the deferred delete never ran
    assert len(tool_call_events) == 1  # only the read-only call executed
    assert len(pending.list_pending("s1")) == 1


async def test_chains_multiple_read_only_tool_calls_across_rounds(
    sqlite_store, fake_vector_store, make_queued_stub_provider, make_stub_provider, plugin_manager
):
    bus = EventBus()
    pending = PendingActionManager(sqlite_store, plugin_manager, bus)
    tool_call_events: list[dict] = []
    bus.subscribe("conversation.tool_call", lambda e: tool_call_events.append(e.payload))

    provider = make_queued_stub_provider(
        responses=[
            AssistantMessage(
                content="checking the time first",
                tool_calls=[ToolCallRequest(id="0", name="get_current_datetime", arguments={})],
            ),
            AssistantMessage(
                content="now checking the active window",
                tool_calls=[ToolCallRequest(id="0", name="get_active_window", arguments={})],
            ),
            AssistantMessage(content="all done", tool_calls=[]),
        ],
        final_reply="Here's what I found.",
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

    chunks = [c async for c in conversation.stream_reply("s1", "what time is it and what's active")]

    assert "".join(chunks).strip() == "Here's what I found."
    assert [e["tool"] for e in tool_call_events] == ["get_current_datetime", "get_active_window"]
    assert provider.chat_call_count == 3  # two tool rounds + one that returned no more calls
    assert pending.list_pending("s1") == []


async def test_chain_halts_automatically_when_a_later_round_needs_confirmation(
    sqlite_store,
    fake_vector_store,
    make_queued_stub_provider,
    make_stub_provider,
    plugin_manager,
    tmp_path,
):
    scratch_file = tmp_path / "scratch.txt"
    scratch_file.write_text("still here")

    bus = EventBus()
    pending = PendingActionManager(sqlite_store, plugin_manager, bus)
    tool_call_events: list[dict] = []
    bus.subscribe("conversation.tool_call", lambda e: tool_call_events.append(e.payload))

    provider = make_queued_stub_provider(
        responses=[
            AssistantMessage(
                content="checking the time first",
                tool_calls=[ToolCallRequest(id="0", name="get_current_datetime", arguments={})],
            ),
            AssistantMessage(
                content="now deleting the scratch file",
                tool_calls=[
                    ToolCallRequest(
                        id="0", name="delete_file", arguments={"path": str(scratch_file)}
                    )
                ],
            ),
            # deliberately no 3rd response queued — if the loop tried a 3rd
            # round, QueuedStubProvider would return an empty-tool_calls
            # AssistantMessage instead, so asserting chat_call_count == 2
            # below proves the loop genuinely stopped after round 2.
        ],
        final_reply="I checked the time and want to delete a file, but need your OK first.",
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

    chunks = [
        c async for c in conversation.stream_reply("s1", "what time is it, then delete scratch")
    ]

    assert "".join(chunks)  # a reply was still produced, explaining it's waiting
    assert scratch_file.exists()  # the deferred delete never ran
    assert provider.chat_call_count == 2  # loop stopped right after the confirmation-needing round
    assert [e["tool"] for e in tool_call_events] == ["get_current_datetime"]
    pending_list = pending.list_pending("s1")
    assert len(pending_list) == 1
    assert pending_list[0]["tool_name"] == "delete_file"


async def test_round_cap_produces_synthetic_limit_message_and_final_answer(
    sqlite_store, fake_vector_store, make_queued_stub_provider, make_stub_provider, plugin_manager
):
    bus = EventBus()
    pending = PendingActionManager(sqlite_store, plugin_manager, bus)
    tool_call_events: list[dict] = []
    bus.subscribe("conversation.tool_call", lambda e: tool_call_events.append(e.payload))

    # Every round keeps requesting another read-only tool call, never
    # stopping on its own — forces the loop to exhaust _MAX_TOOL_CHAIN_ROUNDS.
    responses = [
        AssistantMessage(
            content=f"round {i}",
            tool_calls=[ToolCallRequest(id="0", name="get_current_datetime", arguments={})],
        )
        for i in range(_MAX_TOOL_CHAIN_ROUNDS)
    ]
    provider = make_queued_stub_provider(responses=responses, final_reply="Best guess so far.")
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

    chunks = [c async for c in conversation.stream_reply("s1", "keep checking the time")]

    assert "".join(chunks).strip() == "Best guess so far."
    assert provider.chat_call_count == _MAX_TOOL_CHAIN_ROUNDS  # not one more
    assert len(tool_call_events) == _MAX_TOOL_CHAIN_ROUNDS

    final_call_messages = provider.received_messages[-1]
    assert "tool-call limit" in final_call_messages[-1].content
    assert final_call_messages[-1].role == "user"
