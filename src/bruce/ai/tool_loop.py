"""Bounded multi-round tool-calling loop, extracted from `ConversationManager`
so the Coordinator's Coder phase (`agents/coordinator.py`) can reuse the
*exact same* confirmation-gating logic instead of duplicating it.

Tool calling loops, bounded: each round is one `provider.chat(..., tools=...)`
call; if it requests tools, they're executed (or deferred — see below) and
fed back as the next round's context, so the model can decide to call another
tool based on an earlier result. Chaining stops (no further automatic rounds)
the instant any tool call in a round requires confirmation
(`SafetyLevel.requires_confirmation`) — deferred via `PendingActionManager`.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from bruce.ai.providers.base import ChatMessage, LLMProvider, ToolCallRequest
from bruce.automation.pending_actions import PendingActionManager
from bruce.automation.safety import SafetyLevel
from bruce.core.events import EventBus
from bruce.plugins.manager import PluginManager
from bruce.skills.history import ToolCallHistory

_CODE_FENCE_BLOCK_RE = re.compile(r"```(?:json)?\s*\n?(.*?)```", re.DOTALL)


def _extract_json_objects(text: str) -> list[dict]:
    """Scans `text` for every valid top-level JSON *object* it contains,
    starting the attempt at each `{` in turn and skipping past ones that
    don't parse (stray braces in prose). Handles any number of objects in
    any arrangement — concatenated with no separator, whitespace-separated,
    or interspersed with prose — rather than assuming one specific shape.
    """
    decoder = json.JSONDecoder()
    objects: list[dict] = []
    pos = 0
    length = len(text)
    while pos < length:
        brace_index = text.find("{", pos)
        if brace_index == -1:
            break
        try:
            obj, end = decoder.raw_decode(text, brace_index)
        except json.JSONDecodeError:
            pos = brace_index + 1  # not the start of valid JSON; keep scanning
            continue
        if isinstance(obj, dict):
            objects.append(obj)
        pos = max(end, brace_index + 1)
    return objects


def _recover_tool_call_from_text(content: str, plugins: PluginManager) -> list[ToolCallRequest]:
    """Some models don't reliably populate structured tool_calls and instead
    print JSON object(s) describing the call as plain text content —
    observed live with qwen2.5-coder:14b via Ollama, in four different shapes
    so far (verified directly against Ollama's raw API rather than assumed):
    bare JSON; JSON inside a single ```json fenced block; *multiple* fenced
    blocks interleaved with prose for a multi-call turn; and multiple bare
    JSON objects concatenated with no separator at all. Rather than pattern
    matching each shape individually, this scans for every valid JSON object
    anywhere in the message (or inside each fenced block, if any exist) and
    recovers all of them — one general mechanism instead of an ever-growing
    list of special cases. Recovering these as real tool calls instead of
    silently treating the text as the model's final answer matters because
    the latter would let it narrate a risky action as if it happened without
    ever going through the confirmation gate.
    """
    fenced_blocks = _CODE_FENCE_BLOCK_RE.findall(content)
    texts_to_scan = fenced_blocks if fenced_blocks else [content]

    calls: list[ToolCallRequest] = []
    for raw in texts_to_scan:
        for data in _extract_json_objects(raw.strip()):
            name = data.get("name")
            arguments = data.get("arguments")
            if not isinstance(name, str) or not isinstance(arguments, dict):
                continue
            if plugins.find_tool(name) is None:
                continue
            calls.append(ToolCallRequest(id=str(len(calls)), name=name, arguments=arguments))
    return calls


@dataclass
class ToolLoopResult:
    messages: list[ChatMessage]
    hit_round_cap: bool
    # Set when round 0 needed no tool calls at all — the caller should reuse
    # this text directly instead of paying for a second, redundant LLM call
    # (the same "no wasted second stream_chat()" optimization the original
    # single-round code had).
    immediate_reply: str | None
    # Set when a round stopped because a tool call needed human confirmation
    # — no further automatic rounds ran this call. Callers that wrap this
    # loop in their own outer loop (e.g. the Coordinator's Reviewer rounds)
    # must stop immediately too, rather than reviewing/retrying a blocked
    # action and risking a second, duplicate PendingAction for the same call.
    deferred: bool


async def run_tool_loop(
    provider: LLMProvider,
    plugins: PluginManager,
    pending_actions: PendingActionManager,
    event_bus: EventBus,
    tool_call_history: ToolCallHistory,
    session_id: str,
    messages: list[ChatMessage],
    tools: list[dict],
    temperature: float,
    max_rounds: int,
) -> ToolLoopResult:
    if not tools:
        return ToolLoopResult(
            messages=messages, hit_round_cap=False, immediate_reply=None, deferred=False
        )

    current_messages = messages
    for round_index in range(max_rounds):
        decision = await provider.chat(current_messages, temperature=temperature, tools=tools)
        tool_calls = decision.tool_calls or _recover_tool_call_from_text(decision.content, plugins)

        if not tool_calls:
            if round_index == 0:
                return ToolLoopResult(
                    messages=messages,
                    hit_round_cap=False,
                    immediate_reply=decision.content,
                    deferred=False,
                )
            break  # model decided it's done chaining

        assistant_msg = ChatMessage(
            role="assistant", content=decision.content, tool_calls=tool_calls
        )
        tool_result_messages: list[ChatMessage] = []
        pending_summaries: list[dict] = []
        any_confirmation_needed = False

        for call in tool_calls:
            tool = plugins.find_tool(call.name)
            safety_level = tool.safety_level if tool is not None else SafetyLevel.READ_ONLY

            if safety_level.requires_confirmation:
                any_confirmation_needed = True
                pending = pending_actions.create(
                    session_id, call.name, call.arguments, safety_level
                )
                pending_summaries.append(pending)
                tool_call_history.record(
                    session_id, call.name, call.arguments, safety_level.name, True
                )
                tool_result_messages.append(
                    ChatMessage(
                        role="tool",
                        content=(
                            "This action requires explicit user confirmation before it "
                            f"can run (pending action id: {pending['id']}). Do not call "
                            "this tool again — tell the user what you want to do and "
                            "that you're waiting for their approval."
                        ),
                        tool_call_id=call.id,
                        name=call.name,
                    )
                )
            else:
                result = await plugins.call_tool(call.name, **call.arguments)
                await event_bus.publish(
                    "conversation.tool_call",
                    {"session_id": session_id, "tool": call.name, "arguments": call.arguments},
                )
                tool_call_history.record(
                    session_id, call.name, call.arguments, safety_level.name, False
                )
                tool_result_messages.append(
                    ChatMessage(role="tool", content=result, tool_call_id=call.id, name=call.name)
                )

        if pending_summaries:
            await event_bus.publish(
                "conversation.pending_actions",
                {"session_id": session_id, "actions": pending_summaries},
            )

        current_messages = [*current_messages, assistant_msg, *tool_result_messages]

        if any_confirmation_needed:
            return ToolLoopResult(
                messages=current_messages, hit_round_cap=False, immediate_reply=None, deferred=True
            )
    else:
        current_messages = [
            *current_messages,
            ChatMessage(
                role="user",
                content=(
                    f"You've reached the tool-call limit for this turn "
                    f"({max_rounds} rounds). Give your best answer now "
                    "with what you have, and say plainly if something remains unchecked."
                ),
            ),
        ]
        return ToolLoopResult(
            messages=current_messages, hit_round_cap=True, immediate_reply=None, deferred=False
        )

    return ToolLoopResult(
        messages=current_messages, hit_round_cap=False, immediate_reply=None, deferred=False
    )
