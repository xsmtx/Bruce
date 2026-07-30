"""Ties SQLite (structured/working memory) and ChromaDB (semantic recall) together.

The important behavior: `consider_for_storage` does NOT persist every turn.
It asks the LLM a small, cheap classification question — "is there a durable
fact here worth remembering?" — and only writes a SemanticFact when the
answer is yes. This is what keeps long-term memory meaningful instead of a
dump of the entire conversation history.
"""

from __future__ import annotations

import json
import uuid

from bruce.ai.providers.base import ChatMessage, LLMProvider
from bruce.core.logging import get_logger
from bruce.memory.models import ConversationTurn, SemanticFact
from bruce.memory.store import SqliteStore
from bruce.memory.vector_store import VectorStore

logger = get_logger(__name__)

_CLASSIFIER_SYSTEM_PROMPT = """\
You extract durable facts about the user from a single conversation turn.
A durable fact is something worth remembering weeks from now: a preference,
a project, a routine, a goal, a piece of standing context. Do NOT extract
one-off requests, small talk, or anything already obviously ephemeral.

Respond with ONLY a JSON object, no prose:
{"remember": true/false, "category": "preference|project|routine|goal|other",
 "fact": "<concise first-person-about-the-user fact, or empty string>"}
"""


class MemoryManager:
    def __init__(
        self,
        sqlite: SqliteStore,
        vector_store: VectorStore,
        classifier_provider: LLMProvider,
        max_history_turns: int = 20,
        max_retrieved_facts: int = 6,
    ) -> None:
        self._sqlite = sqlite
        self._vectors = vector_store
        self._classifier = classifier_provider
        self._max_history_turns = max_history_turns
        self._max_retrieved_facts = max_retrieved_facts

    def record_turn(self, session_id: str, role: str, content: str) -> None:
        with self._sqlite.session() as db:
            db.add(ConversationTurn(session_id=session_id, role=role, content=content))

    def get_recent_turns(self, session_id: str) -> list[ChatMessage]:
        with self._sqlite.session() as db:
            rows = (
                db.query(ConversationTurn)
                .filter(ConversationTurn.session_id == session_id)
                .order_by(ConversationTurn.created_at.desc())
                .limit(self._max_history_turns)
                .all()
            )
        return [ChatMessage(role=r.role, content=r.content) for r in reversed(rows)]

    def retrieve_relevant_facts(self, query: str) -> list[str]:
        hits = self._vectors.query(query, n_results=self._max_retrieved_facts)
        return [hit["text"] for hit in hits]

    async def consider_for_storage(
        self, session_id: str, user_text: str, assistant_text: str
    ) -> None:
        raw = ""
        try:
            response = await self._classifier.chat(
                [
                    ChatMessage(role="system", content=_CLASSIFIER_SYSTEM_PROMPT),
                    ChatMessage(
                        role="user",
                        content=f"User said: {user_text}\nAssistant replied: {assistant_text}",
                    ),
                ],
                temperature=0.0,
            )
            raw = response.content
            decision = json.loads(_extract_json(raw))
        except (json.JSONDecodeError, ValueError):
            logger.warning("memory_classifier_bad_output", raw=raw)
            return
        except Exception:
            logger.exception("memory_classifier_failed")
            return

        if not decision.get("remember") or not decision.get("fact"):
            return

        fact_text = str(decision["fact"]).strip()
        category = str(decision.get("category", "other"))
        vector_id = str(uuid.uuid4())

        with self._sqlite.session() as db:
            db.add(
                SemanticFact(
                    category=category,
                    content=fact_text,
                    vector_id=vector_id,
                    source_session_id=session_id,
                )
            )
        self._vectors.add(vector_id, fact_text, {"category": category, "session_id": session_id})
        logger.info("fact_remembered", category=category, fact=fact_text)

    def list_facts(self) -> list[dict[str, str]]:
        with self._sqlite.session() as db:
            rows = db.query(SemanticFact).order_by(SemanticFact.created_at.desc()).all()
            return [
                {
                    "id": r.id,
                    "category": r.category,
                    "content": r.content,
                    "created_at": r.created_at.isoformat(),
                }
                for r in rows
            ]

    def delete_fact(self, fact_id: str) -> bool:
        with self._sqlite.session() as db:
            row = db.get(SemanticFact, fact_id)
            if row is None:
                return False
            if row.vector_id:
                self._vectors.delete(row.vector_id)
            db.delete(row)
            return True


def _extract_json(raw: str) -> str:
    start = raw.find("{")
    end = raw.rfind("}")
    if start == -1 or end == -1 or end < start:
        raise ValueError("no JSON object found in classifier output")
    return raw[start : end + 1]
