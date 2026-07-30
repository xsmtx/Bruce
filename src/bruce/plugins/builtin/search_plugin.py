"""File/project search — the query side of Phase 5's local hybrid RAG.

Registered independently of `search.enabled`: the tool always exists, and
just reports that nothing has been indexed yet if the background
`FileIndexLoop` (`search/indexer.py`) has never run — decoupling tool
availability from indexer state, same as other tools don't gate on
unrelated config sections.
"""

from __future__ import annotations

from bruce.automation.safety import SafetyLevel
from bruce.core.config import get_settings
from bruce.core.logging import get_logger
from bruce.memory.vector_store import VectorStore
from bruce.plugins.base import Plugin, ToolSpec
from bruce.search.hybrid_search import hybrid_search
from bruce.search.keyword_index import KeywordIndex

logger = get_logger(__name__)


async def _search_files(query: str) -> str:
    settings = get_settings()
    search = settings.search
    try:
        vector_store = VectorStore(
            chroma_path=settings.chroma_path,
            collection_name=search.chroma_collection,
            embedding_base_url=settings.llm.base_url,
            embedding_model=settings.memory.embedding_model,
        )
        keyword_index = KeywordIndex(settings.resolve_path(search.sqlite_path))
        results = hybrid_search(vector_store, keyword_index, query, k=search.max_results)
    except Exception:
        logger.exception("search_files_failed")
        return "Error: file search failed. Check that Ollama is reachable."

    if not results:
        return (
            "No results found. If you haven't configured search.watched_paths "
            "and set search.enabled: true yet, nothing has been indexed."
        )

    lines = [f"Found {len(results)} result(s):", ""]
    for result in results:
        lines.append(f"- {result.path}")
        lines.append(f"  {result.snippet}")
    return "\n".join(lines)


class SearchPlugin(Plugin):
    name = "search"
    description = (
        "Searches indexed project files (code, notes, PDFs, Office docs) by meaning and keyword."
    )

    def tools(self) -> list[ToolSpec]:
        return [
            ToolSpec(
                "search_files",
                "Search indexed files for content matching a query, combining semantic "
                "and keyword relevance. Only searches paths configured in "
                "search.watched_paths, if any have been indexed.",
                {
                    "type": "object",
                    "properties": {"query": {"type": "string"}},
                    "required": ["query"],
                },
                _search_files,
                safety_level=SafetyLevel.READ_ONLY,
            )
        ]
