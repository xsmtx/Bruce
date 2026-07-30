"""SQLite FTS5 keyword index — the "keyword" half of hybrid search, plus the
incremental-scan manifest (mtime/hash bookkeeping). Raw `sqlite3`, not
SQLAlchemy: FTS5 virtual tables aren't ORM-modelable, and a dedicated file
(separate from the SQLAlchemy-managed `bruce.db`) means a future FTS5
schema change (which for FTS5 means drop+recreate, not `ALTER TABLE`) can
never collide with `Base.metadata.create_all()`'s startup path.
"""

from __future__ import annotations

import os
import sqlite3
import time
from pathlib import Path


class KeywordIndex:
    def __init__(self, db_path: Path) -> None:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self._create_schema()

    def _create_schema(self) -> None:
        self._conn.execute(
            "CREATE VIRTUAL TABLE IF NOT EXISTS chunks USING fts5("
            "path UNINDEXED, chunk_id UNINDEXED, content, tokenize = 'porter unicode61')"
        )
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS manifest ("
            "path TEXT PRIMARY KEY, mtime REAL NOT NULL, "
            "content_hash TEXT NOT NULL, indexed_at REAL NOT NULL)"
        )
        self._conn.commit()

    def insert_chunk(self, path: str, chunk_id: str, content: str) -> None:
        self._conn.execute(
            "INSERT INTO chunks (path, chunk_id, content) VALUES (?, ?, ?)",
            (_normalize(path), chunk_id, content),
        )
        self._conn.commit()

    def search_keyword(self, query: str, limit: int = 10) -> list[tuple[str, str, str, float]]:
        """Returns (path, chunk_id, snippet, bm25_score) tuples — lower
        bm25_score is more relevant (FTS5 convention)."""
        tokens = query.split()
        if not tokens:
            return []
        # Each token individually double-quoted before building the MATCH
        # expression: raw user text passed directly to MATCH can throw on
        # FTS5 query-syntax characters (AND/OR/NEAR/"/-/*).
        match_expr = " OR ".join('"' + t.replace('"', '""') + '"' for t in tokens)
        cursor = self._conn.execute(
            "SELECT path, chunk_id, snippet(chunks, 2, '[', ']', '...', 10), bm25(chunks) AS score "
            "FROM chunks WHERE chunks MATCH ? ORDER BY score ASC LIMIT ?",
            (match_expr, limit),
        )
        return cursor.fetchall()

    def get_manifest_entry(self, path: str) -> tuple[float, str] | None:
        cursor = self._conn.execute(
            "SELECT mtime, content_hash FROM manifest WHERE path = ?", (_normalize(path),)
        )
        row = cursor.fetchone()
        return (row[0], row[1]) if row is not None else None

    def upsert_manifest_entry(self, path: str, mtime: float, content_hash: str) -> None:
        self._conn.execute(
            "INSERT INTO manifest (path, mtime, content_hash, indexed_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(path) DO UPDATE SET "
            "mtime=excluded.mtime, content_hash=excluded.content_hash, "
            "indexed_at=excluded.indexed_at",
            (_normalize(path), mtime, content_hash, time.time()),
        )
        self._conn.commit()

    def delete_chunks_for_path(self, path: str) -> None:
        normalized = _normalize(path)
        self._conn.execute("DELETE FROM chunks WHERE path = ?", (normalized,))
        self._conn.execute("DELETE FROM manifest WHERE path = ?", (normalized,))
        self._conn.commit()

    def paths_under_root(self, root: str) -> list[str]:
        cursor = self._conn.execute("SELECT path FROM manifest WHERE path LIKE ?", (_prefix(root),))
        return [row[0] for row in cursor.fetchall()]

    def delete_manifest_entries_under_root(self, root: str) -> list[str]:
        paths = self.paths_under_root(root)
        for path in paths:
            self.delete_chunks_for_path(path)
        return paths

    def all_manifest_paths(self) -> list[str]:
        cursor = self._conn.execute("SELECT path FROM manifest")
        return [row[0] for row in cursor.fetchall()]

    def close(self) -> None:
        self._conn.close()


def _normalize(path: str) -> str:
    """Routes every stored/queried path through Path's own string form so
    separator style (forward vs. back slash) can never cause a lookup
    mismatch, regardless of how the caller formatted the string."""
    return str(Path(path))


def _prefix(root: str) -> str:
    """Builds a LIKE prefix pattern anchored at a path *separator* boundary,
    not just a raw string prefix — otherwise root "C:\\a\\b" would also
    match an unrelated "C:\\a\\bc\\file.txt". Doesn't escape literal
    `%`/`_` characters that might appear in a path (narrow edge case, not
    the threat model here — `watched_paths` is user-configured, not
    adversarial input)."""
    normalized = _normalize(root).rstrip("\\/") + os.sep
    return normalized + "%"
