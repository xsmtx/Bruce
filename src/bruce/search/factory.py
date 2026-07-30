"""Builds a FileIndexLoop from config.

Kept separate from `main.py`'s `build_container`, mirroring `vision/factory.py`.
"""

from __future__ import annotations

from bruce.core.config import Settings
from bruce.memory.vector_store import VectorStore
from bruce.search.indexer import FileIndexLoop
from bruce.search.keyword_index import KeywordIndex


def build_file_index_loop(settings: Settings) -> FileIndexLoop:
    search = settings.search
    vector_store = VectorStore(
        chroma_path=settings.chroma_path,
        collection_name=search.chroma_collection,
        embedding_base_url=settings.llm.base_url,
        embedding_model=settings.memory.embedding_model,
    )
    keyword_index = KeywordIndex(settings.resolve_path(search.sqlite_path))
    return FileIndexLoop(
        vector_store=vector_store,
        keyword_index=keyword_index,
        watched_paths=search.watched_paths,
        scan_interval_seconds=search.scan_interval_seconds,
        max_file_size_mb=search.max_file_size_mb,
    )
