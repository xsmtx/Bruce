"""ToolCallLog: an append-only record of every tool call the app has made.
Skill: a named, safety-classified, reusable tool-call sequence -- created
either from a detected repeated pattern or authored manually.

Both share `bruce.memory.models.Base` so they live in the same SQLite
database as everything else -- `SqliteStore.__init__`'s
`Base.metadata.create_all()` already picks up any model registered on
that Base, no wiring changes needed there.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import Boolean, DateTime, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from bruce.memory.models import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(UTC)


class ToolCallLog(Base):
    __tablename__ = "tool_call_log"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    session_id: Mapped[str] = mapped_column(String(64), index=True)
    tool_name: Mapped[str] = mapped_column(String(128))
    arguments_json: Mapped[str] = mapped_column(Text)
    safety_level: Mapped[str] = mapped_column(String(16))
    required_confirmation: Mapped[bool] = mapped_column(Boolean)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Skill(Base):
    __tablename__ = "skills"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(128))
    tool_sequence_json: Mapped[str] = mapped_column(Text)
    # Computed at creation time from the max SafetyLevel across
    # tool_sequence, not re-derived on every read -- a skill's
    # classification shouldn't silently change if a plugin's tools change
    # later.
    safety_level: Mapped[str] = mapped_column(String(16))
    rollback_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    source: Mapped[str] = mapped_column(String(16), default="manual")  # "detected" | "manual"
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
