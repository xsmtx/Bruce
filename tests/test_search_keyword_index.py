"""Real FTS5 against a throwaway sqlite file — no reason to fake this,
since it's local, fast, and the whole point is to test the actual FTS5
schema/queries, not a stand-in for it.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from bruce.search.keyword_index import KeywordIndex


@pytest.fixture
def index(tmp_path: Path) -> KeywordIndex:
    idx = KeywordIndex(tmp_path / "search_index.db")
    yield idx
    idx.close()


def test_search_keyword_ranks_relevant_result_first(index: KeywordIndex):
    index.insert_chunk("a.py", "a.py::0", "def parse_config(path): return yaml.safe_load(path)")
    index.insert_chunk("b.py", "b.py::0", "def unrelated(): print('hello world')")

    results = index.search_keyword("parse_config")

    assert results[0][0] == "a.py"
    assert results[0][1] == "a.py::0"


def test_search_keyword_returns_empty_list_for_empty_query(index: KeywordIndex):
    index.insert_chunk("a.py", "a.py::0", "some content")
    assert index.search_keyword("") == []


def test_search_keyword_does_not_raise_on_fts5_syntax_characters(index: KeywordIndex):
    index.insert_chunk("a.py", "a.py::0", "some content here")
    # AND/OR/NEAR/quote/asterisk/hyphen are all FTS5 query-syntax tokens;
    # each token is individually quoted before building the MATCH
    # expression specifically so raw query text like this can't throw.
    results = index.search_keyword('AND OR NEAR "quoted" wild* -minus')
    assert isinstance(results, list)


def test_manifest_upsert_and_get_roundtrip(index: KeywordIndex):
    assert index.get_manifest_entry("a.py") is None

    index.upsert_manifest_entry("a.py", mtime=123.456, content_hash="deadbeef")
    assert index.get_manifest_entry("a.py") == (123.456, "deadbeef")

    index.upsert_manifest_entry("a.py", mtime=789.0, content_hash="cafef00d")
    assert index.get_manifest_entry("a.py") == (789.0, "cafef00d")


def test_delete_chunks_for_path_removes_only_that_path(index: KeywordIndex):
    index.insert_chunk("a.py", "a.py::0", "content a")
    index.insert_chunk("b.py", "b.py::0", "content b")
    index.upsert_manifest_entry("a.py", mtime=1.0, content_hash="hash-a")
    index.upsert_manifest_entry("b.py", mtime=2.0, content_hash="hash-b")

    index.delete_chunks_for_path("a.py")

    assert index.search_keyword("content") == [
        r for r in index.search_keyword("content") if r[0] == "b.py"
    ]
    assert index.get_manifest_entry("a.py") is None
    assert index.get_manifest_entry("b.py") is not None


def test_paths_under_root_is_separator_boundary_anchored(index: KeywordIndex):
    index.upsert_manifest_entry(r"C:\proj\a.py", mtime=1.0, content_hash="h1")
    index.upsert_manifest_entry(r"C:\projected\b.py", mtime=1.0, content_hash="h2")

    paths = index.paths_under_root(r"C:\proj")

    assert str(Path(r"C:\proj\a.py")) in paths
    assert str(Path(r"C:\projected\b.py")) not in paths


def test_paths_under_root_normalizes_separator_style(index: KeywordIndex):
    index.upsert_manifest_entry("C:/proj/a.py", mtime=1.0, content_hash="h1")

    paths = index.paths_under_root("C:\\proj")

    assert str(Path("C:/proj/a.py")) in paths


def test_delete_manifest_entries_under_root_removes_chunks_and_manifest(index: KeywordIndex):
    index.insert_chunk(r"C:\proj\a.py", r"C:\proj\a.py::0", "content a")
    index.upsert_manifest_entry(r"C:\proj\a.py", mtime=1.0, content_hash="h1")
    index.insert_chunk(r"C:\other\b.py", r"C:\other\b.py::0", "content b")
    index.upsert_manifest_entry(r"C:\other\b.py", mtime=1.0, content_hash="h2")

    removed = index.delete_manifest_entries_under_root(r"C:\proj")

    assert removed == [str(Path(r"C:\proj\a.py"))]
    assert index.get_manifest_entry(r"C:\proj\a.py") is None
    assert index.get_manifest_entry(r"C:\other\b.py") is not None


def test_all_manifest_paths_lists_every_entry(index: KeywordIndex):
    index.upsert_manifest_entry("a.py", mtime=1.0, content_hash="h1")
    index.upsert_manifest_entry("b.py", mtime=1.0, content_hash="h2")

    assert sorted(index.all_manifest_paths()) == sorted([str(Path("a.py")), str(Path("b.py"))])
