"""Unit tests for RRF fusion against canned semantic/keyword result lists —
no real Chroma or FTS5 needed here, just duck-typed fakes implementing the
two query methods `hybrid_search` actually calls.
"""

from __future__ import annotations

from bruce.search.hybrid_search import hybrid_search


class _FakeVectorStore:
    def __init__(self, hits: list[dict]) -> None:
        self._hits = hits

    def query(self, text: str, n_results: int = 6) -> list[dict]:
        return self._hits[:n_results]


class _FakeKeywordIndex:
    def __init__(self, hits: list[tuple[str, str, str, float]]) -> None:
        self._hits = hits

    def search_keyword(self, query: str, limit: int = 10) -> list[tuple[str, str, str, float]]:
        return self._hits[:limit]


def test_result_appearing_in_both_lists_outranks_single_list_hit():
    semantic = [
        {"id": "a.py::0", "text": "semantic text a", "metadata": {"path": "a.py"}, "distance": 0.1},
        {"id": "b.py::0", "text": "semantic text b", "metadata": {"path": "b.py"}, "distance": 0.2},
    ]
    keyword = [
        ("a.py", "a.py::0", "keyword snippet a", 0.5),
    ]
    vector_store = _FakeVectorStore(semantic)
    keyword_index = _FakeKeywordIndex(keyword)

    results = hybrid_search(vector_store, keyword_index, "query", k=10)

    assert results[0].chunk_id == "a.py::0"
    assert results[0].path == "a.py"
    assert len(results) == 2


def test_dedupes_by_chunk_id_shared_across_both_stores():
    semantic = [{"id": "x::0", "text": "t", "metadata": {"path": "x.py"}, "distance": 0.1}]
    keyword = [("x.py", "x::0", "snippet", 0.5)]
    vector_store = _FakeVectorStore(semantic)
    keyword_index = _FakeKeywordIndex(keyword)

    results = hybrid_search(vector_store, keyword_index, "query", k=10)

    assert len(results) == 1
    assert results[0].chunk_id == "x::0"


def test_truncates_to_k():
    semantic = [
        {"id": f"f{i}.py::0", "text": "t", "metadata": {"path": f"f{i}.py"}, "distance": 0.1}
        for i in range(5)
    ]
    vector_store = _FakeVectorStore(semantic)
    keyword_index = _FakeKeywordIndex([])

    results = hybrid_search(vector_store, keyword_index, "query", k=2)

    assert len(results) == 2


def test_higher_rank_in_either_list_scores_higher():
    semantic = [
        {"id": "top.py::0", "text": "t", "metadata": {"path": "top.py"}, "distance": 0.1},
        {"id": "bottom.py::0", "text": "t", "metadata": {"path": "bottom.py"}, "distance": 0.9},
    ]
    vector_store = _FakeVectorStore(semantic)
    keyword_index = _FakeKeywordIndex([])

    results = hybrid_search(vector_store, keyword_index, "query", k=10)

    assert results[0].chunk_id == "top.py::0"
    assert results[0].score > results[1].score


def test_keyword_only_result_still_returned():
    vector_store = _FakeVectorStore([])
    keyword_index = _FakeKeywordIndex([("k.py", "k.py::0", "snippet", 0.5)])

    results = hybrid_search(vector_store, keyword_index, "query", k=10)

    assert len(results) == 1
    assert results[0].path == "k.py"
    assert results[0].snippet == "snippet"


def test_empty_results_from_both_stores_returns_empty_list():
    vector_store = _FakeVectorStore([])
    keyword_index = _FakeKeywordIndex([])

    assert hybrid_search(vector_store, keyword_index, "query", k=10) == []
