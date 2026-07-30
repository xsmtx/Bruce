"""Combines semantic (ChromaDB) and keyword (FTS5) results via Reciprocal
Rank Fusion — chosen specifically because it needs no score normalization
between BM25 and cosine-similarity ranks, only rank position, which is
exactly the mismatched-scoring-system case RRF is designed for.
"""

from __future__ import annotations

from dataclasses import dataclass

from bruce.memory.vector_store import VectorStore
from bruce.search.keyword_index import KeywordIndex

_RRF_K = 60  # the standard constant from the original RRF paper (Cormack et al. 2009)


@dataclass
class SearchResult:
    path: str
    chunk_id: str
    snippet: str
    score: float


def hybrid_search(
    vector_store: VectorStore,
    keyword_index: KeywordIndex,
    query: str,
    k: int = 10,
) -> list[SearchResult]:
    semantic_hits = vector_store.query(query, n_results=k * 2)
    keyword_hits = keyword_index.search_keyword(query, limit=k * 2)

    # chunk_id is the shared key across both stores by construction — the
    # indexer uses the identical f"{path}::{chunk_index}" ID for a chunk's
    # ChromaDB vector and its FTS5 row.
    scores: dict[str, float] = {}
    snippets: dict[str, str] = {}
    paths: dict[str, str] = {}

    for rank, hit in enumerate(semantic_hits):
        chunk_id = hit["id"]
        scores[chunk_id] = scores.get(chunk_id, 0.0) + 1 / (_RRF_K + rank + 1)
        snippets.setdefault(chunk_id, hit["text"][:200])
        paths.setdefault(chunk_id, hit["metadata"].get("path", ""))

    for rank, (path, chunk_id, snippet, _bm25_score) in enumerate(keyword_hits):
        scores[chunk_id] = scores.get(chunk_id, 0.0) + 1 / (_RRF_K + rank + 1)
        snippets.setdefault(chunk_id, snippet)
        paths.setdefault(chunk_id, path)

    ranked_ids = sorted(scores, key=lambda cid: scores[cid], reverse=True)[:k]
    return [
        SearchResult(path=paths[cid], chunk_id=cid, snippet=snippets[cid], score=scores[cid])
        for cid in ranked_ids
    ]
