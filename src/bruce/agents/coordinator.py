"""AgentCoordinator: multi-agent Coordinator. Slice 1: Planner + Coder +
Reviewer. Slice 2: + Architect (pre-planning strategist, always runs once
triggered) + DevOps/Writer (alternative executors, selected by Planner's
`EXECUTOR:` line — not new pipeline stages, just different system-prompt
"hats" on the same execution round loop) + Security (conditional
reviewer, gated by Architect's own read of the original request).

`ConversationManager.stream_reply` delegates a turn here when
`should_handle()` decides it needs multi-step handling; otherwise the
turn is handled by the existing single-round tool loop unchanged. See
docs/ARCHITECTURE.md's "Multi-agent Coordinator" section.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime

from bruce.agents.roles import (
    ARCHITECT_SYSTEM_PROMPT,
    CODER_REVISION_ADDENDUM,
    CODER_ROLE_ADDENDUM,
    DEVOPS_ROLE_ADDENDUM,
    MEETING_ROLE_ADDENDUM,
    PLANNER_SYSTEM_PROMPT,
    RESEARCH_ROLE_ADDENDUM,
    REVIEWER_SYSTEM_PROMPT,
    SECURITY_SYSTEM_PROMPT,
    WRITER_ROLE_ADDENDUM,
    parse_architect_output,
    parse_planner_output,
    parse_reviewer_verdict,
)
from bruce.ai.providers.base import ChatMessage, LLMProvider
from bruce.ai.tool_loop import run_tool_loop
from bruce.automation.pending_actions import PendingActionManager
from bruce.core.events import EventBus
from bruce.core.logging import get_logger
from bruce.plugins.manager import PluginManager
from bruce.skills.history import ToolCallHistory

logger = get_logger(__name__)

_ROUTING_SYSTEM_PROMPT = """\
You decide whether a user's request needs multi-step planning, coding, and
review, or can be answered directly in one pass.

Route to the multi-step pipeline only for requests that genuinely require
several concrete actions (e.g. editing/creating files, running multiple
commands, a multi-part coding or automation task). Do NOT route simple
questions, conversation, or single-step requests.

Respond with ONLY a JSON object, no prose:
{"route_to_agents": true/false, "reason": "<short reason>"}
"""

# Cheap pre-filter: too short to plausibly describe a multi-step task, so
# skip the classifier LLM call entirely — should_handle runs before any
# visible reply on *every* turn, unlike the memory classifier which runs
# after the reply already streamed, so its cost is directly felt as latency.
_MIN_ROUTING_LENGTH = 20

# Same bound as the single-agent path's own tool-chain loop
# (`ai/conversation.py`'s `_MAX_TOOL_CHAIN_ROUNDS`) — the execution phase
# is just that same loop, reused, not a different budget.
_CODER_MAX_TOOL_ROUNDS = 5

_EXECUTOR_ADDENDA = {
    "coder": CODER_ROLE_ADDENDUM,
    "devops": DEVOPS_ROLE_ADDENDUM,
    "writer": WRITER_ROLE_ADDENDUM,
    "research": RESEARCH_ROLE_ADDENDUM,
    "meeting": MEETING_ROLE_ADDENDUM,
}


def _extract_json(raw: str) -> str:
    start = raw.find("{")
    end = raw.rfind("}")
    if start == -1 or end == -1 or end < start:
        raise ValueError("no JSON object found in routing classifier output")
    return raw[start : end + 1]


@dataclass
class AgentRunStatus:
    """A snapshot of one in-flight `AgentCoordinator.run()` call, kept only
    for the lifetime of that call — see `AgentCoordinator._active_runs`."""

    session_id: str
    phase: str  # "architect" | "planning" | "executing" | "reviewing" | "security"
    executor: str | None = None
    round: int | None = None
    started_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))


class AgentCoordinator:
    def __init__(
        self,
        provider: LLMProvider,
        plugins: PluginManager,
        pending_actions: PendingActionManager,
        event_bus: EventBus,
        tool_call_history: ToolCallHistory,
        temperature: float = 0.7,
        max_review_rounds: int = 2,
    ) -> None:
        self._provider = provider
        self._plugins = plugins
        self._pending_actions = pending_actions
        self._events = event_bus
        self._tool_call_history = tool_call_history
        self._temperature = temperature
        self._max_review_rounds = max_review_rounds
        self._active_runs: dict[str, AgentRunStatus] = {}

    def get_active_runs(self) -> list[AgentRunStatus]:
        return list(self._active_runs.values())

    def _set_phase(
        self, session_id: str, phase: str, *, executor: str | None = None, round_: int | None = None
    ) -> None:
        run = self._active_runs.get(session_id)
        now = datetime.now(UTC)
        if run is None:
            self._active_runs[session_id] = AgentRunStatus(
                session_id=session_id, phase=phase, executor=executor, round=round_, updated_at=now
            )
            return
        run.phase = phase
        run.updated_at = now
        if executor is not None:
            run.executor = executor
        if round_ is not None:
            run.round = round_

    async def should_handle(self, user_text: str) -> bool:
        if len(user_text.strip()) < _MIN_ROUTING_LENGTH:
            return False

        raw = ""
        try:
            response = await self._provider.chat(
                [
                    ChatMessage(role="system", content=_ROUTING_SYSTEM_PROMPT),
                    ChatMessage(role="user", content=user_text),
                ],
                temperature=0.0,
            )
            raw = response.content
            decision = json.loads(_extract_json(raw))
        except (json.JSONDecodeError, ValueError):
            logger.warning("agent_routing_bad_output", raw=raw)
            return False
        except Exception:
            logger.exception("agent_routing_failed")
            return False

        return bool(decision.get("route_to_agents", False))

    async def run(
        self, session_id: str, user_text: str, base_messages: list[ChatMessage]
    ) -> AsyncIterator[str]:
        # The whole body is wrapped in try/finally so the registry entry is
        # always removed on the way out, regardless of which of `run()`'s
        # several exit paths (normal completion, the `deferred` early-break,
        # the round-cap `else` branch, or an exception) is taken — this is
        # the one place that needs to know about all of them, rather than
        # duplicating cleanup at each exit point.
        self._set_phase(session_id, "architect")
        try:
            tools = self._plugins.tool_specs()

            # --- Architect: pre-planning strategist, always runs once triggered ---
            architect_response = await self._provider.chat(
                [
                    ChatMessage(role="system", content=ARCHITECT_SYSTEM_PROMPT),
                    ChatMessage(role="user", content=user_text),
                ],
                temperature=self._temperature,
            )
            approach, security_review = parse_architect_output(architect_response.content)
            await self._events.publish(
                "agent.architecture_decided",
                {
                    "session_id": session_id,
                    "approach": approach,
                    "security_review": security_review,
                },
            )

            # --- Planner: picks the executor (coder/devops/writer) + steps ---
            self._set_phase(session_id, "planning")
            plan_response = await self._provider.chat(
                [
                    ChatMessage(role="system", content=PLANNER_SYSTEM_PROMPT),
                    ChatMessage(role="user", content=f"Chosen approach: {approach}\n\n{user_text}"),
                ],
                temperature=self._temperature,
            )
            executor, plan = parse_planner_output(plan_response.content)
            await self._events.publish(
                "agent.plan_created", {"session_id": session_id, "plan": plan, "executor": executor}
            )
            role_addendum_template = _EXECUTOR_ADDENDA[executor]

            coder_messages = list(base_messages)
            feedback: str | None = None
            passed = False
            coder_summary = ""

            for round_index in range(self._max_review_rounds):
                self._set_phase(session_id, "executing", executor=executor, round_=round_index)
                addendum = role_addendum_template.format(plan=plan)
                if feedback:
                    addendum += CODER_REVISION_ADDENDUM.format(feedback=feedback)
                round_messages = [*coder_messages, ChatMessage(role="system", content=addendum)]

                result = await run_tool_loop(
                    provider=self._provider,
                    plugins=self._plugins,
                    pending_actions=self._pending_actions,
                    event_bus=self._events,
                    tool_call_history=self._tool_call_history,
                    session_id=session_id,
                    messages=round_messages,
                    tools=tools,
                    temperature=self._temperature,
                    max_rounds=_CODER_MAX_TOOL_ROUNDS,
                )

                if result.deferred:
                    # Same rule as the single-agent path: a confirmation-needed
                    # tool call halts all further automatic rounds. Reviewing or
                    # retrying a blocked action here would risk a second,
                    # duplicate PendingAction for the same call. `passed` stays
                    # False, which also correctly skips the Security phase below
                    # (nothing was actually reviewed and approved this turn).
                    coder_messages = result.messages
                    break

                coder_messages = result.messages
                if result.immediate_reply is not None:
                    coder_summary = result.immediate_reply
                else:
                    summary_response = await self._provider.chat(
                        coder_messages, temperature=self._temperature
                    )
                    coder_summary = summary_response.content

                self._set_phase(session_id, "reviewing", round_=round_index)
                review_response = await self._provider.chat(
                    [
                        ChatMessage(role="system", content=REVIEWER_SYSTEM_PROMPT),
                        ChatMessage(
                            role="user",
                            content=(
                                f"Original request: {user_text}\n\nPlan:\n{plan}\n\n"
                                f"{executor.capitalize()}'s summary:\n{coder_summary}"
                            ),
                        ),
                    ],
                    temperature=0.0,
                )
                passed, comments = parse_reviewer_verdict(review_response.content)
                await self._events.publish(
                    "agent.review_verdict",
                    {
                        "session_id": session_id,
                        "round": round_index,
                        "passed": passed,
                        "comments": comments,
                    },
                )
                if passed:
                    break
                feedback = comments
            else:
                coder_messages = [
                    *coder_messages,
                    ChatMessage(
                        role="user",
                        content=(
                            f"You've reached the review-round limit for this turn "
                            f"({self._max_review_rounds} rounds) without a passing review. "
                            "Give your best final answer now, and say plainly what still "
                            "needs attention."
                        ),
                    ),
                ]

            # --- Security: conditional, once, only after a passing review ---
            # `security_review and passed` correctly excludes both the
            # `deferred` early-break (Reviewer never ran) and the round-cap
            # `else` branch (Reviewer ran but never passed) — no separate
            # check needed inside the loop for either case.
            if security_review and passed:
                self._set_phase(session_id, "security")
                security_response = await self._provider.chat(
                    [
                        ChatMessage(role="system", content=SECURITY_SYSTEM_PROMPT),
                        ChatMessage(
                            role="user",
                            content=(
                                f"Original request: {user_text}\n\nPlan:\n{plan}\n\n"
                                f"Completed work summary:\n{coder_summary}"
                            ),
                        ),
                    ],
                    temperature=0.0,
                )
                security_passed, security_comments = parse_reviewer_verdict(
                    security_response.content
                )
                await self._events.publish(
                    "agent.security_verdict",
                    {
                        "session_id": session_id,
                        "passed": security_passed,
                        "comments": security_comments,
                    },
                )
                if not security_passed:
                    # Deliberately not another automatic revision round (unlike
                    # a Reviewer FAIL) — a security concern usually needs a
                    # human decision, not another autonomous attempt to
                    # silently fix it. Surfaced as an explicit caveat instead.
                    coder_messages = [
                        *coder_messages,
                        ChatMessage(
                            role="user",
                            content=(
                                "A security review flagged a concern with this work: "
                                f"{security_comments}\nMention this plainly to the user in "
                                "your final answer — do not hide or minimize it."
                            ),
                        ),
                    ]

            async for chunk in self._provider.stream_chat(
                coder_messages, temperature=self._temperature
            ):
                yield chunk
        finally:
            self._active_runs.pop(session_id, None)
