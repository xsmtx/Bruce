"""SkillStore: create/list/get/delete named, safety-classified tool-call
sequences. Execution lives in skills/runner.py, which uses get() to look
a Skill up before running it.
"""

from __future__ import annotations

import json
from typing import Any

from bruce.automation.safety import SafetyLevel
from bruce.memory.store import SqliteStore
from bruce.plugins.manager import PluginManager
from bruce.skills.models import Skill


def _to_dict(skill: Skill) -> dict[str, Any]:
    safety_level = SafetyLevel[skill.safety_level]
    return {
        "id": skill.id,
        "name": skill.name,
        "tool_sequence": json.loads(skill.tool_sequence_json),
        "safety_level": skill.safety_level,
        "requires_confirmation": safety_level.requires_confirmation,
        "rollback_notes": skill.rollback_notes,
        "source": skill.source,
        "created_at": skill.created_at.isoformat(),
    }


class SkillStore:
    def __init__(self, sqlite: SqliteStore, plugin_manager: PluginManager) -> None:
        self._sqlite = sqlite
        self._plugins = plugin_manager

    def _classify(self, tool_sequence: list[str]) -> SafetyLevel:
        levels = []
        for tool_name in tool_sequence:
            tool = self._plugins.find_tool(tool_name)
            # Unknown tool (renamed/removed since detection ran, or a typo
            # in a manually-authored skill) -- default to HIGH, not the
            # permissive READ_ONLY. "Unknown risk defaults to
            # confirm-required" is already this codebase's convention
            # (see config/default.yaml's MCP default_safety_level comment).
            levels.append(tool.safety_level if tool is not None else SafetyLevel.HIGH)
        return max(levels)

    def create(
        self,
        name: str,
        tool_sequence: list[str],
        rollback_notes: str | None = None,
        source: str = "manual",
    ) -> dict[str, Any]:
        if not tool_sequence:
            raise ValueError("tool_sequence must not be empty")

        safety_level = self._classify(tool_sequence)
        with self._sqlite.session() as db:
            skill = Skill(
                name=name,
                tool_sequence_json=json.dumps(tool_sequence),
                safety_level=safety_level.name,
                rollback_notes=rollback_notes,
                source=source,
            )
            db.add(skill)
            db.flush()
            return _to_dict(skill)

    def get(self, skill_id: str) -> dict[str, Any] | None:
        with self._sqlite.session() as db:
            row = db.get(Skill, skill_id)
            return _to_dict(row) if row is not None else None

    def list_all(self) -> list[dict[str, Any]]:
        with self._sqlite.session() as db:
            rows = db.query(Skill).order_by(Skill.created_at.desc()).all()
            return [_to_dict(row) for row in rows]

    def delete(self, skill_id: str) -> bool:
        with self._sqlite.session() as db:
            row = db.get(Skill, skill_id)
            if row is None:
                return False
            db.delete(row)
            return True

    def exists_for_sequence(self, tool_sequence: tuple[str, ...] | list[str]) -> bool:
        target = json.dumps(list(tool_sequence))
        with self._sqlite.session() as db:
            return db.query(Skill).filter(Skill.tool_sequence_json == target).first() is not None
