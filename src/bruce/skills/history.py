"""ToolCallHistory: records every tool call ai/tool_loop.py's run_tool_loop()
makes -- both immediately-executed and confirmation-required ones -- as the
persistent data source future Phase 7 work (repeated-workflow detection,
Skill creation) will read from. Recording itself has no opinion about
patterns or Skills; it just remembers what happened.
"""

from __future__ import annotations

import json
from typing import Any

from bruce.memory.store import SqliteStore
from bruce.skills.models import ToolCallLog


def _to_dict(entry: ToolCallLog) -> dict[str, Any]:
    return {
        "id": entry.id,
        "session_id": entry.session_id,
        "tool_name": entry.tool_name,
        "arguments": json.loads(entry.arguments_json),
        "safety_level": entry.safety_level,
        "required_confirmation": entry.required_confirmation,
        "created_at": entry.created_at.isoformat(),
    }


class ToolCallHistory:
    def __init__(self, sqlite: SqliteStore) -> None:
        self._sqlite = sqlite

    def record(
        self,
        session_id: str,
        tool_name: str,
        arguments: dict[str, Any],
        safety_level: str,
        required_confirmation: bool,
    ) -> None:
        with self._sqlite.session() as db:
            db.add(
                ToolCallLog(
                    session_id=session_id,
                    tool_name=tool_name,
                    arguments_json=json.dumps(arguments),
                    safety_level=safety_level,
                    required_confirmation=required_confirmation,
                )
            )

    def list_recent(self, session_id: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        with self._sqlite.session() as db:
            query = db.query(ToolCallLog)
            if session_id is not None:
                query = query.filter(ToolCallLog.session_id == session_id)
            rows = query.order_by(ToolCallLog.created_at.desc()).limit(limit).all()
            return [_to_dict(row) for row in rows]

    def list_all_chronological(self, session_id: str | None = None) -> list[dict[str, Any]]:
        """Oldest-first, unlimited -- for pattern detection, which needs the
        full history in the order it actually happened, not a capped recent
        glance (that's what `list_recent` is for)."""
        with self._sqlite.session() as db:
            query = db.query(ToolCallLog)
            if session_id is not None:
                query = query.filter(ToolCallLog.session_id == session_id)
            rows = query.order_by(ToolCallLog.created_at.asc()).all()
            return [_to_dict(row) for row in rows]
