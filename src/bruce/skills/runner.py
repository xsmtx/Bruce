"""run_skill(): executes a saved Skill's tool_sequence step by step,
reusing ai/tool_loop.py's exact confirmation-gating logic (real, current
SafetyLevel per tool, deferred via PendingActionManager, recorded via
ToolCallHistory) rather than a second, parallel mechanism.

Halts at the first step that needs confirmation, with no automatic
resume after approval -- the same deliberate choice
ai/conversation.py's module docstring already documents for the regular
tool-chain loop. Tool failures don't halt a run: PluginManager.call_tool()
never raises, it returns an error string indistinguishable in type from
a success result, so every non-deferred step just executes and the run
continues regardless of what its result string says.
"""

from __future__ import annotations

from typing import Any

from bruce.automation.pending_actions import PendingActionManager
from bruce.automation.safety import SafetyLevel
from bruce.plugins.manager import PluginManager
from bruce.skills.history import ToolCallHistory


async def run_skill(
    skill: dict[str, Any],
    arguments: list[dict[str, Any]],
    session_id: str,
    plugins: PluginManager,
    pending_actions: PendingActionManager,
    tool_call_history: ToolCallHistory,
) -> dict[str, Any]:
    tool_sequence: list[str] = skill["tool_sequence"]
    if len(arguments) != len(tool_sequence):
        raise ValueError(
            f"arguments must have exactly {len(tool_sequence)} entries "
            f"(one per tool_sequence step), got {len(arguments)}"
        )

    steps: list[dict[str, Any]] = []
    completed = True

    for tool_name, call_args in zip(tool_sequence, arguments, strict=True):
        tool = plugins.find_tool(tool_name)
        # Current, real safety level -- not the Skill's stored
        # classification, since a plugin's tools can change since the
        # Skill was created and execution must gate on real risk now.
        safety_level = tool.safety_level if tool is not None else SafetyLevel.HIGH

        if safety_level.requires_confirmation:
            pending = pending_actions.create(session_id, tool_name, call_args, safety_level)
            tool_call_history.record(session_id, tool_name, call_args, safety_level.name, True)
            steps.append(
                {
                    "tool_name": tool_name,
                    "status": "deferred",
                    "result": None,
                    "pending_action_id": pending["id"],
                }
            )
            completed = False
            break

        result = await plugins.call_tool(tool_name, **call_args)
        tool_call_history.record(session_id, tool_name, call_args, safety_level.name, False)
        steps.append(
            {
                "tool_name": tool_name,
                "status": "executed",
                "result": result,
                "pending_action_id": None,
            }
        )

    return {
        "skill_id": skill["id"],
        "session_id": session_id,
        "completed": completed,
        "steps": steps,
    }
