"""SQLAlchemy models backing the four memory kinds.

- ConversationTurn: raw dialogue (conversation/working memory), scoped by session.
- EpisodicEvent: "something happened" records (e.g. "deployed project X on 2026-07-29").
- SemanticFact: durable facts about the user (preferences, projects, routines).
- PersonalityTrait: adjustable traits, seeded from config, mutated as the
  assistant's personality evolves over time (evolution logic: later phase).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import DateTime, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


class ConversationTurn(Base):
    __tablename__ = "conversation_turns"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    session_id: Mapped[str] = mapped_column(String(64), index=True)
    role: Mapped[str] = mapped_column(String(16))
    content: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class EpisodicEvent(Base):
    __tablename__ = "episodic_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    session_id: Mapped[str] = mapped_column(String(64), index=True)
    summary: Mapped[str] = mapped_column(Text)
    vector_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class SemanticFact(Base):
    __tablename__ = "semantic_facts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    category: Mapped[str] = mapped_column(String(64))  # e.g. "preference", "project", "routine"
    content: Mapped[str] = mapped_column(Text)
    vector_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    source_session_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class PersonalityTrait(Base):
    __tablename__ = "personality_traits"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    trait: Mapped[str] = mapped_column(Text, unique=True)
    weight: Mapped[float] = mapped_column(default=1.0)
    source: Mapped[str] = mapped_column(String(16), default="seed")  # "seed" | "learned"
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now
    )
