"""AgentCoordinator tests (multi-agent Coordinator: slice 1 — Planner +
Coder + Reviewer; slice 2 — + Architect + DevOps/Writer executor
selection + conditional Security). Uses `QueuedStubProvider` throughout
since each phase needs a *different* canned response in sequence — a
stateless `StubProvider` can't model "Architect call, then Planner call,
then Coder call, then Reviewer call" (same reasoning
`test_conversation_confirmation.py` already established for the bounded
tool-chain loop this reuses).

Every `run()` test's first queued response is now Architect's (slice 2
added this as an unconditional first phase); Planner's response is
second. A Planner response with no `EXECUTOR:` line defaults to `"coder"`
(backward compatible with slice 1's plain plan-text responses).
"""

from __future__ import annotations

import pytest

from bruce.agents.coordinator import AgentCoordinator
from bruce.ai.conversation import ConversationManager
from bruce.ai.providers.base import AssistantMessage, ChatMessage, ToolCallRequest
from bruce.automation.pending_actions import PendingActionManager
from bruce.core.config import PersonalityConfig
from bruce.core.events import EventBus
from bruce.memory.memory_manager import MemoryManager
from bruce.plugins.manager import PluginManager
from bruce.skills.history import ToolCallHistory

_NO_SECURITY_ARCHITECT = AssistantMessage(
    content="Straightforward approach.\nSECURITY_REVIEW: NO", tool_calls=[]
)
_SECURITY_FLAGGED_ARCHITECT = AssistantMessage(
    content="Touches sensitive data.\nSECURITY_REVIEW: YES", tool_calls=[]
)


@pytest.fixture
async def plugin_manager():
    manager = PluginManager(enabled=["datetime", "file_ops"])
    await manager.load_enabled()
    return manager


@pytest.fixture
def pending(sqlite_store, plugin_manager):
    return PendingActionManager(sqlite_store, plugin_manager, EventBus())


@pytest.fixture
def tool_call_history(sqlite_store):
    return ToolCallHistory(sqlite_store)


_AGENT_TOPICS = [
    "agent.architecture_decided",
    "agent.plan_created",
    "agent.review_verdict",
    "agent.security_verdict",
]


def _events(bus: EventBus) -> list[tuple[str, dict]]:
    collected: list[tuple[str, dict]] = []
    for topic in _AGENT_TOPICS:
        bus.subscribe(topic, lambda e: collected.append((e.topic, e.payload)))
    return collected


# --- should_handle (unaffected by slice 2 — no Architect call involved) ---


async def test_should_handle_skips_classifier_for_short_messages(
    plugin_manager, pending, tool_call_history, make_queued_stub_provider
):
    provider = make_queued_stub_provider(responses=[AssistantMessage(content="never used")])
    coordinator = AgentCoordinator(provider, plugin_manager, pending, EventBus(), tool_call_history)

    result = await coordinator.should_handle("hi")

    assert result is False
    assert provider.chat_call_count == 0


async def test_should_handle_fails_safe_to_false_on_bad_json(
    plugin_manager, pending, tool_call_history, make_queued_stub_provider
):
    provider = make_queued_stub_provider(responses=[AssistantMessage(content="not json at all")])
    coordinator = AgentCoordinator(provider, plugin_manager, pending, EventBus(), tool_call_history)

    result = await coordinator.should_handle("please refactor this whole module carefully")

    assert result is False
    assert provider.chat_call_count == 1


async def test_should_handle_returns_true_on_route_to_agents_true(
    plugin_manager, pending, tool_call_history, make_queued_stub_provider
):
    provider = make_queued_stub_provider(
        responses=[AssistantMessage(content='{"route_to_agents": true, "reason": "multi-step"}')]
    )
    coordinator = AgentCoordinator(provider, plugin_manager, pending, EventBus(), tool_call_history)

    assert await coordinator.should_handle("please refactor this whole module carefully") is True


async def test_should_handle_returns_false_on_route_to_agents_false(
    plugin_manager, pending, tool_call_history, make_queued_stub_provider
):
    provider = make_queued_stub_provider(
        responses=[AssistantMessage(content='{"route_to_agents": false, "reason": "simple"}')]
    )
    coordinator = AgentCoordinator(provider, plugin_manager, pending, EventBus(), tool_call_history)

    assert await coordinator.should_handle("what is today's date roughly speaking") is False


# --- run(): happy path, default coder executor ---


async def test_run_happy_path_read_only_tool_executes_and_reviewer_passes(
    plugin_manager, sqlite_store, make_queued_stub_provider
):
    bus = EventBus()
    events = _events(bus)
    provider = make_queued_stub_provider(
        responses=[
            _NO_SECURITY_ARCHITECT,  # Architect
            AssistantMessage(content="1. Get the current time.", tool_calls=[]),  # Planner
            AssistantMessage(
                content="",
                tool_calls=[ToolCallRequest(id="0", name="get_current_datetime", arguments={})],
            ),  # Coder round 0
            AssistantMessage(content="Done, got the time.", tool_calls=[]),  # Coder round 1
            AssistantMessage(content="I fetched the time.", tool_calls=[]),  # coder summary
            AssistantMessage(content="PASS\nLooks correct.", tool_calls=[]),  # Reviewer
        ],
        final_reply="Here's the current time you asked for.",
    )
    pending_mgr = PendingActionManager(sqlite_store, plugin_manager, bus)
    coordinator = AgentCoordinator(
        provider, plugin_manager, pending_mgr, bus, ToolCallHistory(sqlite_store)
    )
    base_messages = [ChatMessage(role="user", content="what time is it, tell me now please")]

    chunks = [
        c async for c in coordinator.run("s1", "what time is it, tell me now please", base_messages)
    ]

    assert "".join(chunks).strip() == "Here's the current time you asked for."
    assert provider.chat_call_count == 6
    assert [e[0] for e in events] == [
        "agent.architecture_decided",
        "agent.plan_created",
        "agent.review_verdict",
    ]
    plan_event = next(e for e in events if e[0] == "agent.plan_created")
    assert plan_event[1]["executor"] == "coder"  # no EXECUTOR: line -> default
    assert events[-1][1]["passed"] is True


# --- run(): devops executor selected via Planner's EXECUTOR: line ---


async def test_run_uses_devops_addendum_when_planner_selects_it(
    plugin_manager, sqlite_store, make_queued_stub_provider
):
    bus = EventBus()
    events = _events(bus)
    provider = make_queued_stub_provider(
        responses=[
            _NO_SECURITY_ARCHITECT,  # Architect
            AssistantMessage(
                content="EXECUTOR: devops\n1. Check git status.", tool_calls=[]
            ),  # Planner
            AssistantMessage(
                content="Status checked, clean.", tool_calls=[]
            ),  # Coder(devops), immediate_reply
            AssistantMessage(content="PASS", tool_calls=[]),  # Reviewer
        ],
        final_reply="All clean, nothing to commit.",
    )
    pending_mgr = PendingActionManager(sqlite_store, plugin_manager, bus)
    coordinator = AgentCoordinator(
        provider, plugin_manager, pending_mgr, bus, ToolCallHistory(sqlite_store)
    )
    base_messages = [ChatMessage(role="user", content="check the git status and report back")]

    chunks = [
        c
        async for c in coordinator.run("s1", "check the git status and report back", base_messages)
    ]

    assert "".join(chunks).strip() == "All clean, nothing to commit."
    plan_event = next(e for e in events if e[0] == "agent.plan_created")
    assert plan_event[1]["executor"] == "devops"
    assert plan_event[1]["plan"] == "1. Check git status."  # EXECUTOR: line stripped
    # The round's system-prompt addendum actually sent to the model must
    # reflect the DevOps framing, not the default Coder one.
    devops_addendum_seen = any(
        m.role == "system" and "DevOps specialist" in m.content
        for msgs in provider.received_messages
        for m in msgs
    )
    assert devops_addendum_seen


async def test_run_uses_research_addendum_when_planner_selects_it(
    plugin_manager, sqlite_store, make_queued_stub_provider
):
    bus = EventBus()
    events = _events(bus)
    provider = make_queued_stub_provider(
        responses=[
            _NO_SECURITY_ARCHITECT,  # Architect
            AssistantMessage(
                content="EXECUTOR: research\n1. Look up current information.", tool_calls=[]
            ),  # Planner
            AssistantMessage(
                content="Found the answer via search: X is true as of today.", tool_calls=[]
            ),  # Research, immediate_reply
            AssistantMessage(content="PASS", tool_calls=[]),  # Reviewer
        ],
        final_reply="Here's what I found.",
    )
    pending_mgr = PendingActionManager(sqlite_store, plugin_manager, bus)
    coordinator = AgentCoordinator(
        provider, plugin_manager, pending_mgr, bus, ToolCallHistory(sqlite_store)
    )
    base_messages = [ChatMessage(role="user", content="find out the current answer to this")]

    chunks = [
        c async for c in coordinator.run("s1", "find out the current answer to this", base_messages)
    ]

    assert "".join(chunks).strip() == "Here's what I found."
    plan_event = next(e for e in events if e[0] == "agent.plan_created")
    assert plan_event[1]["executor"] == "research"
    research_addendum_seen = any(
        m.role == "system" and "Research specialist" in m.content
        for msgs in provider.received_messages
        for m in msgs
    )
    assert research_addendum_seen


async def test_run_uses_meeting_addendum_when_planner_selects_it(
    plugin_manager, sqlite_store, make_queued_stub_provider
):
    bus = EventBus()
    events = _events(bus)
    provider = make_queued_stub_provider(
        responses=[
            _NO_SECURITY_ARCHITECT,  # Architect
            AssistantMessage(
                content="EXECUTOR: meeting\n1. Summarize the transcript.", tool_calls=[]
            ),  # Planner
            AssistantMessage(
                content="Summary: decided X. Action items: - Alice to do Y.", tool_calls=[]
            ),  # Meeting, immediate_reply
            AssistantMessage(content="PASS", tool_calls=[]),  # Reviewer
        ],
        final_reply="Here's the meeting summary.",
    )
    pending_mgr = PendingActionManager(sqlite_store, plugin_manager, bus)
    coordinator = AgentCoordinator(
        provider, plugin_manager, pending_mgr, bus, ToolCallHistory(sqlite_store)
    )
    base_messages = [ChatMessage(role="user", content="summarize this meeting transcript for me")]

    chunks = [
        c
        async for c in coordinator.run(
            "s1", "summarize this meeting transcript for me", base_messages
        )
    ]

    assert "".join(chunks).strip() == "Here's the meeting summary."
    plan_event = next(e for e in events if e[0] == "agent.plan_created")
    assert plan_event[1]["executor"] == "meeting"
    meeting_addendum_seen = any(
        m.role == "system" and "Meeting specialist" in m.content
        for msgs in provider.received_messages
        for m in msgs
    )
    assert meeting_addendum_seen


# --- run(): deferred confirmation ---


async def test_run_stops_immediately_on_deferred_confirmation_no_duplicate_pending(
    plugin_manager, sqlite_store, tmp_path, make_queued_stub_provider
):
    scratch = tmp_path / "scratch.txt"
    scratch.write_text("do not delete")

    bus = EventBus()
    events = _events(bus)
    pending_mgr = PendingActionManager(sqlite_store, plugin_manager, bus)
    provider = make_queued_stub_provider(
        responses=[
            _NO_SECURITY_ARCHITECT,  # Architect
            AssistantMessage(content="1. Delete the scratch file.", tool_calls=[]),  # Planner
            AssistantMessage(
                content="",
                tool_calls=[
                    ToolCallRequest(id="0", name="delete_file", arguments={"path": str(scratch)})
                ],
            ),  # Coder round 0 -> HIGH safety, defers
        ],
        final_reply="I need your approval before I can delete the file.",
    )
    coordinator = AgentCoordinator(
        provider,
        plugin_manager,
        pending_mgr,
        bus,
        ToolCallHistory(sqlite_store),
        max_review_rounds=2,
    )
    base_messages = [ChatMessage(role="user", content="please delete the scratch file for me")]

    chunks = [
        c
        async for c in coordinator.run("s1", "please delete the scratch file for me", base_messages)
    ]

    assert scratch.exists()
    assert provider.chat_call_count == 3  # Architect + Planner + Coder round 0, no Reviewer
    assert [e[0] for e in events] == ["agent.architecture_decided", "agent.plan_created"]
    pending_list = pending_mgr.list_pending("s1")
    assert len(pending_list) == 1  # not duplicated
    assert pending_list[0]["tool_name"] == "delete_file"
    assert "".join(chunks).strip() == "I need your approval before I can delete the file."


async def test_run_deferred_with_security_flagged_never_calls_security(
    plugin_manager, sqlite_store, tmp_path, make_queued_stub_provider
):
    """Regression test for the exact `passed`-initialization/control-flow
    requirement: a deferred round must skip Security even when Architect
    flagged security_review=True, since Reviewer never actually ran."""
    scratch = tmp_path / "credentials.txt"
    scratch.write_text("secret")

    bus = EventBus()
    events = _events(bus)
    pending_mgr = PendingActionManager(sqlite_store, plugin_manager, bus)
    provider = make_queued_stub_provider(
        responses=[
            _SECURITY_FLAGGED_ARCHITECT,  # Architect flags security_review=True
            AssistantMessage(content="1. Delete the file.", tool_calls=[]),  # Planner
            AssistantMessage(
                content="",
                tool_calls=[
                    ToolCallRequest(id="0", name="delete_file", arguments={"path": str(scratch)})
                ],
            ),  # Coder round 0 -> defers
        ],
        final_reply="I need your approval before I can delete that file.",
    )
    coordinator = AgentCoordinator(
        provider,
        plugin_manager,
        pending_mgr,
        bus,
        ToolCallHistory(sqlite_store),
        max_review_rounds=2,
    )
    base_messages = [
        ChatMessage(role="user", content="please delete this sensitive credentials file")
    ]

    chunks = [
        c
        async for c in coordinator.run(
            "s1", "please delete this sensitive credentials file", base_messages
        )
    ]

    assert provider.chat_call_count == 3  # no Reviewer, no Security call
    assert [e[0] for e in events] == ["agent.architecture_decided", "agent.plan_created"]
    assert "".join(chunks)


# --- run(): round cap ---


async def test_run_gives_up_gracefully_after_max_review_rounds(
    plugin_manager, pending, tool_call_history, make_queued_stub_provider
):
    bus = EventBus()
    events = _events(bus)
    provider = make_queued_stub_provider(
        responses=[
            _NO_SECURITY_ARCHITECT,  # Architect
            AssistantMessage(content="1. Do the thing.", tool_calls=[]),  # Planner
            AssistantMessage(content="Attempt 1 done.", tool_calls=[]),  # Coder round 0
            AssistantMessage(content="FAIL: not good enough", tool_calls=[]),  # Reviewer round 0
            AssistantMessage(content="Attempt 2 done.", tool_calls=[]),  # Coder round 1
            AssistantMessage(
                content="FAIL: still not good enough", tool_calls=[]
            ),  # Reviewer round 1
        ],
        final_reply="I tried twice but couldn't get it fully right.",
    )
    coordinator = AgentCoordinator(
        provider, plugin_manager, pending, bus, tool_call_history, max_review_rounds=2
    )
    base_messages = [ChatMessage(role="user", content="do a complicated multi-step thing please")]

    chunks = [
        c
        async for c in coordinator.run(
            "s1", "do a complicated multi-step thing please", base_messages
        )
    ]

    assert provider.chat_call_count == 6
    verdicts = [e[1]["passed"] for e in events if e[0] == "agent.review_verdict"]
    assert verdicts == [False, False]
    assert "".join(chunks).strip() == "I tried twice but couldn't get it fully right."


async def test_run_round_cap_with_security_flagged_never_calls_security(
    plugin_manager, pending, tool_call_history, make_queued_stub_provider
):
    """Same regression as the deferred case, for the other non-passing
    exit path: Reviewer ran but never passed, so Security must still be
    skipped even though Architect flagged security_review=True."""
    bus = EventBus()
    events = _events(bus)
    provider = make_queued_stub_provider(
        responses=[
            _SECURITY_FLAGGED_ARCHITECT,
            AssistantMessage(content="1. Do the sensitive thing.", tool_calls=[]),
            AssistantMessage(content="Attempt 1 done.", tool_calls=[]),
            AssistantMessage(content="FAIL: not good enough", tool_calls=[]),
        ],
        final_reply="Couldn't get it right.",
    )
    coordinator = AgentCoordinator(
        provider, plugin_manager, pending, bus, tool_call_history, max_review_rounds=1
    )
    base_messages = [ChatMessage(role="user", content="handle this sensitive credential task")]

    chunks = [
        c
        async for c in coordinator.run("s1", "handle this sensitive credential task", base_messages)
    ]

    assert "agent.security_verdict" not in [e[0] for e in events]
    assert "".join(chunks)


# --- run(): conditional Security ---


async def test_run_security_not_invoked_when_not_flagged(
    plugin_manager, sqlite_store, make_queued_stub_provider
):
    bus = EventBus()
    events = _events(bus)
    provider = make_queued_stub_provider(
        responses=[
            _NO_SECURITY_ARCHITECT,
            AssistantMessage(content="1. Do a simple thing.", tool_calls=[]),
            AssistantMessage(content="Done.", tool_calls=[]),
            AssistantMessage(content="PASS", tool_calls=[]),
        ],
        final_reply="Done, all good.",
    )
    pending_mgr = PendingActionManager(sqlite_store, plugin_manager, bus)
    coordinator = AgentCoordinator(
        provider, plugin_manager, pending_mgr, bus, ToolCallHistory(sqlite_store)
    )
    base_messages = [ChatMessage(role="user", content="do a simple non-sensitive task please")]

    chunks = [
        c
        async for c in coordinator.run("s1", "do a simple non-sensitive task please", base_messages)
    ]

    assert provider.chat_call_count == 4  # architect, planner, coder, reviewer -- no security
    assert "agent.security_verdict" not in [e[0] for e in events]
    assert "".join(chunks)


async def test_run_security_fail_surfaces_as_caveat_without_extra_coder_round(
    plugin_manager, sqlite_store, make_queued_stub_provider
):
    bus = EventBus()
    events = _events(bus)
    provider = make_queued_stub_provider(
        responses=[
            _SECURITY_FLAGGED_ARCHITECT,
            AssistantMessage(content="EXECUTOR: coder\n1. Write the config file.", tool_calls=[]),
            AssistantMessage(
                content="Wrote the API key to config.yaml in plaintext.", tool_calls=[]
            ),  # Coder immediate_reply
            AssistantMessage(content="PASS", tool_calls=[]),  # Reviewer
            AssistantMessage(content="FAIL: plaintext secret storage", tool_calls=[]),  # Security
        ],
        final_reply="Done, but heads up: the key was stored in plaintext.",
    )
    pending_mgr = PendingActionManager(sqlite_store, plugin_manager, bus)
    coordinator = AgentCoordinator(
        provider,
        plugin_manager,
        pending_mgr,
        bus,
        ToolCallHistory(sqlite_store),
        max_review_rounds=2,
    )
    base_messages = [ChatMessage(role="user", content="store my API key in a config file please")]

    chunks = [
        c
        async for c in coordinator.run(
            "s1", "store my API key in a config file please", base_messages
        )
    ]

    # architect, planner, coder, reviewer, security -- NOT a second coder/reviewer round
    assert provider.chat_call_count == 5
    security_events = [e for e in events if e[0] == "agent.security_verdict"]
    assert len(security_events) == 1
    assert security_events[0][1]["passed"] is False
    # the caveat instruction must have reached the final synthesis call
    last_messages = provider.received_messages[-1]
    assert any("security review flagged" in (m.content or "").lower() for m in last_messages)
    assert "".join(chunks)


async def test_run_security_pass_does_not_add_caveat(
    plugin_manager, sqlite_store, make_queued_stub_provider
):
    bus = EventBus()
    events = _events(bus)
    provider = make_queued_stub_provider(
        responses=[
            _SECURITY_FLAGGED_ARCHITECT,
            AssistantMessage(content="1. Handle the credential safely.", tool_calls=[]),
            AssistantMessage(content="Stored the key using the OS keychain.", tool_calls=[]),
            AssistantMessage(content="PASS", tool_calls=[]),  # Reviewer
            AssistantMessage(content="PASS", tool_calls=[]),  # Security
        ],
        final_reply="Done, stored securely.",
    )
    pending_mgr = PendingActionManager(sqlite_store, plugin_manager, bus)
    coordinator = AgentCoordinator(
        provider, plugin_manager, pending_mgr, bus, ToolCallHistory(sqlite_store)
    )
    base_messages = [ChatMessage(role="user", content="store this credential securely please")]

    chunks = [
        c
        async for c in coordinator.run("s1", "store this credential securely please", base_messages)
    ]

    security_events = [e for e in events if e[0] == "agent.security_verdict"]
    assert security_events[0][1]["passed"] is True
    last_messages = provider.received_messages[-1]
    assert not any("security review flagged" in (m.content or "").lower() for m in last_messages)
    assert "".join(chunks)


# --- ConversationManager integration: fallback on Coordinator failure ---


class _BrokenCoordinator:
    async def should_handle(self, user_text: str) -> bool:
        return True

    async def run(self, session_id, user_text, base_messages):
        raise RuntimeError("boom")
        yield ""  # pragma: no cover - makes this an async generator


async def test_conversation_manager_falls_back_when_coordinator_raises(
    sqlite_store, fake_vector_store, make_stub_provider
):
    """A broken Coordinator must never leave a turn with no reply at all —
    it degrades to the existing single-agent path, same philosophy as every
    other fail-open startup path in this codebase (plugin load failures,
    voice/vision/search loop startup, MCP connect timeouts)."""
    plugin_manager = PluginManager(enabled=[])
    await plugin_manager.load_enabled()
    bus = EventBus()
    pending_mgr = PendingActionManager(sqlite_store, plugin_manager, bus)
    provider = make_stub_provider(reply="Fallback reply from the normal path.")
    memory = MemoryManager(sqlite_store, fake_vector_store, make_stub_provider())
    conversation = ConversationManager(
        provider=provider,
        memory=memory,
        sqlite=sqlite_store,
        personality_config=PersonalityConfig(base_traits=[], language_policy=""),
        plugins=plugin_manager,
        pending_actions=pending_mgr,
        event_bus=bus,
        tool_call_history=ToolCallHistory(sqlite_store),
        coordinator=_BrokenCoordinator(),
    )

    chunks = [c async for c in conversation.stream_reply("s1", "do something complicated please")]

    assert "".join(chunks)  # non-empty — the turn still produced a reply


# --- Active-run registry (slice 6): AgentCoordinator.get_active_runs() ---


async def test_registry_empty_before_run(plugin_manager, pending, make_queued_stub_provider):
    provider = make_queued_stub_provider(responses=[_NO_SECURITY_ARCHITECT])
    coordinator = AgentCoordinator(provider, plugin_manager, pending, EventBus(), tool_call_history)

    assert coordinator.get_active_runs() == []


async def test_registry_populated_mid_run_and_cleared_on_normal_completion(
    plugin_manager, sqlite_store, make_queued_stub_provider
):
    """Wraps the provider to snapshot the registry's phases right after each
    chat() call returns -- proves the registry actually updates through the
    real phase transitions during a run, not just that it's empty before
    and after (which a no-op implementation could also satisfy)."""
    bus = EventBus()
    inner = make_queued_stub_provider(
        responses=[
            _NO_SECURITY_ARCHITECT,  # Architect
            AssistantMessage(content="1. Get the current time.", tool_calls=[]),  # Planner
            AssistantMessage(
                content="",
                tool_calls=[ToolCallRequest(id="0", name="get_current_datetime", arguments={})],
            ),  # Coder round 0
            AssistantMessage(content="Done, got the time.", tool_calls=[]),  # Coder round 1
            AssistantMessage(content="I fetched the time.", tool_calls=[]),  # coder summary
            AssistantMessage(content="PASS\nLooks correct.", tool_calls=[]),  # Reviewer
        ],
        final_reply="Here's the current time you asked for.",
    )
    coordinator_holder: dict[str, AgentCoordinator] = {}
    phase_snapshots: list[list[str]] = []

    class _SnapshotProvider:
        async def chat(self, messages, *, temperature=0.7, tools=None):
            result = await inner.chat(messages, temperature=temperature, tools=tools)
            phase_snapshots.append(
                [run.phase for run in coordinator_holder["coordinator"].get_active_runs()]
            )
            return result

        async def stream_chat(self, messages, *, temperature=0.7):
            async for chunk in inner.stream_chat(messages, temperature=temperature):
                yield chunk

        async def list_models(self):
            return await inner.list_models()

    pending_mgr = PendingActionManager(sqlite_store, plugin_manager, bus)
    coordinator = AgentCoordinator(
        _SnapshotProvider(), plugin_manager, pending_mgr, bus, ToolCallHistory(sqlite_store)
    )
    coordinator_holder["coordinator"] = coordinator
    base_messages = [ChatMessage(role="user", content="what time is it, tell me now please")]

    assert coordinator.get_active_runs() == []

    chunks = [
        c async for c in coordinator.run("s1", "what time is it, tell me now please", base_messages)
    ]

    assert "".join(chunks).strip() == "Here's the current time you asked for."
    all_phases_seen = {phase for snapshot in phase_snapshots for phase in snapshot}
    assert "architect" in all_phases_seen
    assert "planning" in all_phases_seen
    assert "executing" in all_phases_seen
    assert "reviewing" in all_phases_seen
    # Every snapshot has exactly one entry for this session -- never zero
    # (registry populated too late) or more than one (a leaked duplicate).
    assert all(len(snapshot) == 1 for snapshot in phase_snapshots)
    assert coordinator.get_active_runs() == []  # cleared once the run finished


async def test_registry_cleared_when_run_defers_on_confirmation(
    plugin_manager, sqlite_store, tmp_path, make_queued_stub_provider
):
    scratch = tmp_path / "scratch.txt"
    scratch.write_text("do not delete")
    bus = EventBus()
    pending_mgr = PendingActionManager(sqlite_store, plugin_manager, bus)
    provider = make_queued_stub_provider(
        responses=[
            _NO_SECURITY_ARCHITECT,
            AssistantMessage(content="1. Delete the scratch file.", tool_calls=[]),
            AssistantMessage(
                content="",
                tool_calls=[
                    ToolCallRequest(id="0", name="delete_file", arguments={"path": str(scratch)})
                ],
            ),
        ],
        final_reply="I need your approval before I can delete the file.",
    )
    coordinator = AgentCoordinator(
        provider,
        plugin_manager,
        pending_mgr,
        bus,
        ToolCallHistory(sqlite_store),
        max_review_rounds=2,
    )
    base_messages = [ChatMessage(role="user", content="please delete the scratch file for me")]

    [c async for c in coordinator.run("s1", "please delete the scratch file for me", base_messages)]

    assert coordinator.get_active_runs() == []


async def test_registry_cleared_after_round_cap_exhausted(
    plugin_manager, pending, tool_call_history, make_queued_stub_provider
):
    bus = EventBus()
    provider = make_queued_stub_provider(
        responses=[
            _NO_SECURITY_ARCHITECT,
            AssistantMessage(content="1. Do the thing.", tool_calls=[]),
            AssistantMessage(content="Attempt 1 done.", tool_calls=[]),
            AssistantMessage(content="FAIL: not good enough", tool_calls=[]),
            AssistantMessage(content="Attempt 2 done.", tool_calls=[]),
            AssistantMessage(content="FAIL: still not good enough", tool_calls=[]),
        ],
        final_reply="I tried twice but couldn't get it fully right.",
    )
    coordinator = AgentCoordinator(
        provider, plugin_manager, pending, bus, tool_call_history, max_review_rounds=2
    )
    base_messages = [ChatMessage(role="user", content="do a complicated multi-step thing please")]

    [
        c
        async for c in coordinator.run(
            "s1", "do a complicated multi-step thing please", base_messages
        )
    ]

    assert coordinator.get_active_runs() == []


async def test_registry_cleared_when_run_raises(plugin_manager, pending, tool_call_history):
    class _RaisingProvider:
        async def chat(self, messages, *, temperature=0.7, tools=None):
            raise RuntimeError("boom")

        async def stream_chat(self, messages, *, temperature=0.7):
            raise RuntimeError("boom")
            yield ""  # pragma: no cover - makes this an async generator

        async def list_models(self):
            return []

    coordinator = AgentCoordinator(
        _RaisingProvider(), plugin_manager, pending, EventBus(), tool_call_history
    )
    base_messages = [ChatMessage(role="user", content="do something please")]

    with pytest.raises(RuntimeError):
        [c async for c in coordinator.run("s1", "do something please", base_messages)]

    assert coordinator.get_active_runs() == []
