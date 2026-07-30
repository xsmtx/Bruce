"""FileIndexLoop: periodic, incremental background file indexer.

Same shape as `vision/pipeline.py`'s `VisionLoop`: a periodic tick, each
tick individually try/excepted so one bad file or a transient error never
kills the loop. "File-watched" is satisfied by incremental re-scanning
(skip unchanged files via a cheap mtime check, only pay for extraction and
embedding when content genuinely changed) on the same timer-tick model
`VisionLoop` already uses — not a new file-watching dependency.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
from pathlib import Path

from bruce.core.logging import get_logger
from bruce.memory.vector_store import VectorStore
from bruce.search.chunking import chunk_text
from bruce.search.extractors import SUPPORTED_SUFFIXES, extract_text
from bruce.search.keyword_index import KeywordIndex

logger = get_logger(__name__)

_MAX_DEPTH = 15  # generous — real project trees nest deeper than repo-type detection needs
_IGNORED_DIR_NAMES = {"node_modules", "venv", "__pycache__", "dist", "build", "target", "vendor"}


def _should_skip_dir(name: str) -> bool:
    if name == ".github":
        return False
    if name.startswith("."):
        return True
    return name in _IGNORED_DIR_NAMES


def _should_skip_file(name: str) -> bool:
    # Credential hygiene: watched_paths points at real project roots that
    # may contain secrets never meant to become semantically searchable.
    return name == ".env" or name.startswith(".env.")


class FileIndexLoop:
    def __init__(
        self,
        vector_store: VectorStore,
        keyword_index: KeywordIndex,
        watched_paths: list[str],
        scan_interval_seconds: int,
        max_file_size_mb: int,
    ) -> None:
        self._vectors = vector_store
        self._keywords = keyword_index
        self._watched_paths = [str(Path(p)) for p in watched_paths]
        self._scan_interval = scan_interval_seconds
        self._max_file_size_bytes = max_file_size_mb * 1024 * 1024
        self._task: asyncio.Task | None = None
        self._purge_removed_roots()

    def _purge_removed_roots(self) -> None:
        """A watched_paths root dropped from config is never walked again,
        so without this its manifest rows and vectors would leak
        permanently — run once at construction, not every tick."""
        roots_with_sep = [root.rstrip("\\/") + "\\" for root in self._watched_paths]
        for path in self._keywords.all_manifest_paths():
            if not any(path.startswith(root) for root in roots_with_sep):
                self._keywords.delete_chunks_for_path(path)
                self._vectors.delete_where({"path": path})

    def start(self) -> None:
        if self._task is not None:
            return
        self._task = asyncio.create_task(self._run())
        logger.info("file_index_loop_started")

    async def stop(self) -> None:
        if self._task is None:
            return
        self._task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await self._task
        self._task = None
        logger.info("file_index_loop_stopped")

    async def _run(self) -> None:
        while True:
            await asyncio.sleep(self._scan_interval)
            try:
                await self._tick()
            except Exception:
                logger.exception("file_index_tick_failed")

    async def _tick(self) -> None:
        for root in self._watched_paths:
            await self._scan_root(root)

    async def _scan_root(self, root: str) -> None:
        root_path = Path(root)
        if not root_path.exists():
            logger.warning("search_watched_path_missing", path=root)
            return

        visited: set[str] = set()
        stack: list[tuple[Path, int]] = [(root_path, 0)]
        while stack:
            current, depth = stack.pop()
            try:
                entries = list(current.iterdir())
            except OSError:
                continue
            for entry in entries:
                if entry.is_dir():
                    if _should_skip_dir(entry.name):
                        continue
                    if depth < _MAX_DEPTH:
                        stack.append((entry, depth + 1))
                    continue
                if _should_skip_file(entry.name) or entry.suffix.lower() not in SUPPORTED_SUFFIXES:
                    continue
                await self._maybe_index_file(entry, visited)

        # Orphan cleanup: manifest entries under this root not seen this walk
        # (removed/renamed files) — piggybacks on the walk already done.
        known = set(self._keywords.paths_under_root(root))
        for orphaned_path in known - visited:
            self._keywords.delete_chunks_for_path(orphaned_path)
            self._vectors.delete_where({"path": orphaned_path})

    async def _maybe_index_file(self, entry: Path, visited: set[str]) -> None:
        normalized = str(entry)
        visited.add(normalized)

        try:
            stat = entry.stat()
        except OSError:
            return
        if stat.st_size > self._max_file_size_bytes:
            return

        existing = self._keywords.get_manifest_entry(normalized)
        if existing is not None and existing[0] == stat.st_mtime:
            return  # cheap stat-only check, no read needed

        text = await asyncio.to_thread(extract_text, entry)
        if text is None:
            return
        new_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()

        if existing is not None and existing[1] == new_hash:
            # mtime changed but content didn't (e.g. touched, not edited) —
            # avoid paying for re-chunk/re-embed, but keep mtime fresh.
            self._keywords.upsert_manifest_entry(normalized, stat.st_mtime, new_hash)
            return

        self._keywords.delete_chunks_for_path(normalized)
        self._vectors.delete_where({"path": normalized})

        chunks = chunk_text(text)
        for i, chunk in enumerate(chunks):
            chunk_id = f"{normalized}::{i}"
            metadata = {"path": normalized, "chunk_index": i}
            await asyncio.to_thread(self._vectors.upsert, chunk_id, chunk, metadata)
            self._keywords.insert_chunk(normalized, chunk_id, chunk)

        self._keywords.upsert_manifest_entry(normalized, stat.st_mtime, new_hash)
