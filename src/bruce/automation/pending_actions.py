"""Tracks risky tool calls awaiting explicit human approval.

`create()` is called by `ConversationManager` when the model proposes a tool
call whose `SafetyLevel` requires confirmation — it does NOT execute the
tool. `approve()`/`deny()` are only ever called from a real human action (a
UI button click, or a keyword-matched voice reply) — never from model
output. See docs/ARCHITECTURE.md's "Confirmation framework" section.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from bruce.automation.models import PendingAction
from bruce.automation.safety import SafetyLevel
from bruce.core.events import EventBus
from bruce.core.logging import get_logger
from bruce.memory.store import SqliteStore
from bruce.plugins.manager import PluginManager

logger = get_logger(__name__)


def _to_dict(action: PendingAction) -> dict[str, Any]:
    return {
        "id": action.id,
        "session_id": action.session_id,
        "tool_name": action.tool_name,
        "arguments": json.loads(action.arguments_json),
        "safety_level": action.safety_level,
        "status": action.status,
        "result": action.result,
        "created_at": action.created_at.isoformat(),
        "resolved_at": action.resolved_at.isoformat() if action.resolved_at else None,
    }


class PendingActionManager:
    def __init__(
        self, sqlite: SqliteStore, plugin_manager: PluginManager, event_bus: EventBus
    ) -> None:
        self._sqlite = sqlite
        self._plugins = plugin_manager
        self._events = event_bus

    def create(
        self,
        session_id: str,
        tool_name: str,
        arguments: dict[str, Any],
        safety_level: SafetyLevel,
    ) -> dict[str, Any]:
        with self._sqlite.session() as db:
            action = PendingAction(
                session_id=session_id,
                tool_name=tool_name,
                arguments_json=json.dumps(arguments),
                safety_level=safety_level.name,
            )
            db.add(action)
            db.flush()
            return _to_dict(action)

    def list_pending(self, session_id: str | None = None) -> list[dict[str, Any]]:
        with self._sqlite.session() as db:
            query = db.query(PendingAction).filter(PendingAction.status == "pending")
            if session_id is not None:
                query = query.filter(PendingAction.session_id == session_id)
            rows = query.order_by(PendingAction.created_at.desc()).all()
            return [_to_dict(r) for r in rows]

    async def approve(self, action_id: str) -> dict[str, Any]:
        arguments, tool_name = self._claim(action_id)
        result = await self._plugins.call_tool(tool_name, **arguments)
        return await self._resolve(action_id, status="executed", result=result)

    async def deny(self, action_id: str) -> dict[str, Any]:
        return await self._resolve(action_id, status="denied", result=None)

    def _claim(self, action_id: str) -> tuple[dict[str, Any], str]:
        """Atomically flips a pending action to "approving" so a double
        click/utterance can't execute it twice."""
        with self._sqlite.session() as db:
            action = db.get(PendingAction, action_id)
            if action is None:
                raise ValueError(f"No such pending action: {action_id}")
            if action.status != "pending":
                raise ValueError(f"Pending action {action_id} already resolved ({action.status})")
            arguments = json.loads(action.arguments_json)
            tool_name = action.tool_name
            action.status = "approving"
            db.flush()
            return arguments, tool_name

    async def _resolve(self, action_id: str, status: str, result: str | None) -> dict[str, Any]:
        with self._sqlite.session() as db:
            action = db.get(PendingAction, action_id)
            if action is None:
                raise ValueError(f"No such pending action: {action_id}")
            action.status = status
            action.result = result
            action.resolved_at = datetime.now(UTC)
            db.flush()
            payload = _to_dict(action)
        logger.info("pending_action_resolved", action_id=action_id, status=status)
        await self._events.publish("automation.action_resolved", payload)
        return payload
