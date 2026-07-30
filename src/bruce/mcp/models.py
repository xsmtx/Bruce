"""McpServer: a configured MCP server connection (local stdio or remote HTTP).

Shares `bruce.memory.models.Base` so it lives in the same SQLite database as
everything else — `SqliteStore.__init__`'s `Base.metadata.create_all()`
already picks up any model registered on that Base, no wiring changes
needed there. Same pattern as `automation/models.py`'s `PendingAction`.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import Boolean, DateTime, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from bruce.memory.models import Base


def _now() -> datetime:
    return datetime.now(UTC)


class McpServer(Base):
    __tablename__ = "mcp_servers"

    name: Mapped[str] = mapped_column(String(128), primary_key=True)
    transport: Mapped[str] = mapped_column(String(16))  # "stdio" | "http"
    command: Mapped[str | None] = mapped_column(String(512), nullable=True)
    args_json: Mapped[str] = mapped_column(Text, default="[]")
    env_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    # Human-set trust decision — never derived from the server itself.
    default_safety_level: Mapped[str] = mapped_column(String(16), default="HIGH")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    source: Mapped[str] = mapped_column(String(16), default="api")  # "seed" | "api"
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
