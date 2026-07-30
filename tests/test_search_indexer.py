"""FileIndexLoop tests: real tmp_path file tree + real FTS5 KeywordIndex,
but the FakeVectorStore stand-in from conftest.py (no live Ollama needed —
the indexer only ever calls upsert/delete_where on the vector store, never
query, so the fake's lack of real similarity ranking doesn't matter here).
`extract_text` is wrapped with a call-counting spy (not disabled) so it
still does real extraction, letting these tests assert exactly when re-
indexing does and doesn't happen.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from bruce.search import indexer as indexer_module
from bruce.search.indexer import FileIndexLoop
from bruce.search.keyword_index import KeywordIndex

_BASE_TIME = 1_700_000_000.0


def _set_mtime(path: Path, mtime: float) -> None:
    os.utime(path, (mtime, mtime))


@pytest.fixture
def extract_spy(monkeypatch):
    real_extract_text = indexer_module.extract_text
    calls: list[Path] = []

    def _spy(path: Path):
        calls.append(path)
        return real_extract_text(path)

    monkeypatch.setattr(indexer_module, "extract_text", _spy)
    return calls


@pytest.fixture
def keyword_index(tmp_path: Path) -> KeywordIndex:
    idx = KeywordIndex(tmp_path / "search_index.db")
    yield idx
    idx.close()


def _make_loop(vector_store, keyword_index, watched_paths, *, max_file_size_mb=20) -> FileIndexLoop:
    return FileIndexLoop(
        vector_store=vector_store,
        keyword_index=keyword_index,
        watched_paths=watched_paths,
        scan_interval_seconds=9999,
        max_file_size_mb=max_file_size_mb,
    )


async def test_initial_scan_indexes_supported_files_and_skips_ignored(
    tmp_path, fake_vector_store, keyword_index, extract_spy
):
    root = tmp_path / "project"
    root.mkdir()
    (root / "a.py").write_text("print('a')", encoding="utf-8")
    (root / "b.md").write_text("hello world", encoding="utf-8")
    (root / ".env").write_text("SECRET=1", encoding="utf-8")
    (root / "data.bin").write_bytes(b"\x00\x01")
    node_modules = root / "node_modules"
    node_modules.mkdir()
    (node_modules / "ignored.js").write_text("ignored", encoding="utf-8")

    for f in [
        root / "a.py",
        root / "b.md",
        root / ".env",
        root / "data.bin",
        node_modules / "ignored.js",
    ]:
        _set_mtime(f, _BASE_TIME)

    loop = _make_loop(fake_vector_store, keyword_index, [str(root)])
    await loop._tick()

    extracted_names = {p.name for p in extract_spy}
    assert extracted_names == {"a.py", "b.md"}

    manifest_paths = keyword_index.all_manifest_paths()
    assert str(root / "a.py") in manifest_paths
    assert str(root / "b.md") in manifest_paths
    assert not any(".env" in p for p in manifest_paths)
    assert not any("ignored.js" in p for p in manifest_paths)

    assert any(
        item["metadata"]["path"] == str(root / "a.py") for item in fake_vector_store._items.values()
    )
    assert any(
        item["metadata"]["path"] == str(root / "b.md") for item in fake_vector_store._items.values()
    )


async def test_second_tick_with_no_changes_does_not_reextract(
    tmp_path, fake_vector_store, keyword_index, extract_spy
):
    root = tmp_path / "project"
    root.mkdir()
    (root / "a.py").write_text("print('a')", encoding="utf-8")
    _set_mtime(root / "a.py", _BASE_TIME)

    loop = _make_loop(fake_vector_store, keyword_index, [str(root)])
    await loop._tick()
    assert len(extract_spy) == 1

    extract_spy.clear()
    await loop._tick()
    assert extract_spy == []  # unchanged mtime -> cheap stat-only skip, no extraction


async def test_touched_but_unchanged_content_refreshes_manifest_without_reembedding(
    tmp_path, fake_vector_store, keyword_index, extract_spy
):
    root = tmp_path / "project"
    root.mkdir()
    (root / "a.py").write_text("print('a')", encoding="utf-8")
    _set_mtime(root / "a.py", _BASE_TIME)

    loop = _make_loop(fake_vector_store, keyword_index, [str(root)])
    await loop._tick()

    upsert_calls: list[str] = []
    original_upsert = fake_vector_store.upsert

    def _counting_upsert(vector_id, text, metadata):
        upsert_calls.append(vector_id)
        return original_upsert(vector_id, text, metadata)

    fake_vector_store.upsert = _counting_upsert

    _set_mtime(root / "a.py", _BASE_TIME + 10)  # mtime changes, content does not
    extract_spy.clear()
    await loop._tick()

    assert len(extract_spy) == 1  # must re-read to hash and confirm content is unchanged
    assert upsert_calls == []  # but must not re-embed since the hash matched


async def test_changed_content_reextracts_only_the_changed_file(
    tmp_path, fake_vector_store, keyword_index, extract_spy
):
    root = tmp_path / "project"
    root.mkdir()
    (root / "a.py").write_text("print('a')", encoding="utf-8")
    (root / "b.md").write_text("hello world", encoding="utf-8")
    _set_mtime(root / "a.py", _BASE_TIME)
    _set_mtime(root / "b.md", _BASE_TIME)

    loop = _make_loop(fake_vector_store, keyword_index, [str(root)])
    await loop._tick()
    extract_spy.clear()

    (root / "b.md").write_text("goodbye world", encoding="utf-8")
    _set_mtime(root / "b.md", _BASE_TIME + 10)
    await loop._tick()

    assert [p.name for p in extract_spy] == ["b.md"]
    stored_texts = [item["text"] for item in fake_vector_store._items.values()]
    assert any("goodbye world" in t for t in stored_texts)
    assert not any("hello world" in t for t in stored_texts)


async def test_deleted_file_chunks_are_orphan_cleaned(
    tmp_path, fake_vector_store, keyword_index, extract_spy
):
    root = tmp_path / "project"
    root.mkdir()
    (root / "a.py").write_text("print('a')", encoding="utf-8")
    _set_mtime(root / "a.py", _BASE_TIME)

    loop = _make_loop(fake_vector_store, keyword_index, [str(root)])
    await loop._tick()
    assert keyword_index.all_manifest_paths() != []

    (root / "a.py").unlink()
    await loop._tick()

    assert keyword_index.all_manifest_paths() == []
    assert fake_vector_store._items == {}


async def test_files_over_size_cap_are_skipped(
    tmp_path, fake_vector_store, keyword_index, extract_spy
):
    root = tmp_path / "project"
    root.mkdir()
    big_file = root / "big.txt"
    big_file.write_text("x" * 2000, encoding="utf-8")
    _set_mtime(big_file, _BASE_TIME)

    loop = _make_loop(fake_vector_store, keyword_index, [str(root)], max_file_size_mb=0)
    await loop._tick()

    assert extract_spy == []
    assert keyword_index.all_manifest_paths() == []


async def test_removed_root_is_purged_on_construction(
    tmp_path, fake_vector_store, keyword_index, extract_spy
):
    root = tmp_path / "project"
    root.mkdir()
    (root / "a.py").write_text("print('a')", encoding="utf-8")
    _set_mtime(root / "a.py", _BASE_TIME)

    loop = _make_loop(fake_vector_store, keyword_index, [str(root)])
    await loop._tick()
    assert keyword_index.all_manifest_paths() != []
    assert fake_vector_store._items != {}

    _make_loop(fake_vector_store, keyword_index, [])  # root dropped from config

    assert keyword_index.all_manifest_paths() == []
    assert fake_vector_store._items == {}


async def test_start_stop_lifecycle(fake_vector_store, keyword_index, tmp_path):
    loop = _make_loop(fake_vector_store, keyword_index, [str(tmp_path)])

    loop.start()
    task = loop._task
    assert task is not None

    loop.start()  # second start is a no-op
    assert loop._task is task

    await loop.stop()
    assert loop._task is None

    await loop.stop()  # idempotent
    assert loop._task is None
