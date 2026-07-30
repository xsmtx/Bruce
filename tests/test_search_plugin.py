"""Plugin-level tests stub `hybrid_search` (and the VectorStore/KeywordIndex
constructors it's fed) entirely — a plugin-layer test shouldn't need a real
index, same convention as test_screen_plugin.py faking `get_settings`
rather than hitting real Tesseract config.
"""

from __future__ import annotations

from bruce.automation.safety import SafetyLevel
from bruce.plugins.builtin import search_plugin
from bruce.plugins.builtin.search_plugin import SearchPlugin
from bruce.search.hybrid_search import SearchResult


class _FakeSearchSettings:
    def __init__(self) -> None:
        self.chroma_collection = "bruce_file_index"
        self.sqlite_path = "data/search_index.db"
        self.max_results = 10


class _FakeSettings:
    def __init__(self) -> None:
        self.search = _FakeSearchSettings()
        self.chroma_path = "data/chroma"

        class _Llm:
            base_url = "http://localhost:11434"

        class _Memory:
            embedding_model = "nomic-embed-text"

        self.llm = _Llm()
        self.memory = _Memory()

    def resolve_path(self, relative: str):
        return relative


def _tool():
    tools = {t.name: t for t in SearchPlugin().tools()}
    return tools["search_files"]


def _patch(monkeypatch, *, hybrid_search_result):
    monkeypatch.setattr(search_plugin, "get_settings", lambda: _FakeSettings())
    monkeypatch.setattr(search_plugin, "VectorStore", lambda **kwargs: object())
    monkeypatch.setattr(search_plugin, "KeywordIndex", lambda *args, **kwargs: object())
    monkeypatch.setattr(
        search_plugin, "hybrid_search", lambda *args, **kwargs: hybrid_search_result
    )


def test_tool_has_expected_shape_and_safety_level():
    tool = _tool()
    assert tool.name == "search_files"
    assert tool.safety_level == SafetyLevel.READ_ONLY
    assert tool.parameters["required"] == ["query"]


async def test_no_results_reports_graceful_message_not_error(monkeypatch):
    _patch(monkeypatch, hybrid_search_result=[])

    result = await _tool().handler(query="anything")

    assert "No results found" in result


async def test_results_are_formatted_with_path_and_snippet(monkeypatch):
    results = [
        SearchResult(path="a.py", chunk_id="a.py::0", snippet="def foo(): ...", score=0.9),
        SearchResult(path="b.md", chunk_id="b.md::0", snippet="notes about foo", score=0.5),
    ]
    _patch(monkeypatch, hybrid_search_result=results)

    result = await _tool().handler(query="foo")

    assert "a.py" in result
    assert "def foo(): ..." in result
    assert "b.md" in result
    assert "notes about foo" in result


async def test_exception_during_search_returns_error_message_not_raise(monkeypatch):
    monkeypatch.setattr(search_plugin, "get_settings", lambda: _FakeSettings())
    monkeypatch.setattr(search_plugin, "VectorStore", lambda **kwargs: object())
    monkeypatch.setattr(search_plugin, "KeywordIndex", lambda *args, **kwargs: object())

    def _raise(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(search_plugin, "hybrid_search", _raise)

    result = await _tool().handler(query="anything")

    assert "Error" in result
