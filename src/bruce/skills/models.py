"""ToolCallLog: an append-only record of every tool call the app has made.

Shares `bruce.memory.models.Base` so it lives in the same SQLite database
as everything else -- `SqliteStore.__init__`'s `Base.metadata.create_all()`
already picks up any model registered on that Base, no wiring changes
needed there. Unlike `automation/models.py`'s `PendingAction`, this has no
status/lifecycle -- it's a plain log, written once per call, read by
whatever Phase 7 slice eventually mines it for repeated patterns.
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
