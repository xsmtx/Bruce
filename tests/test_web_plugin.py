"""web_plugin tests mock only the actual network boundary (the `DDGS`
class, `trafilatura.fetch_url`), matching how Ollama itself is stubbed
rather than every layer around it — `trafilatura.extract()` still runs for
real against canned-but-realistic HTML, so extraction logic is genuinely
exercised, not assumed."""

from __future__ import annotations

from bruce.plugins.builtin import web_plugin
from bruce.plugins.builtin.web_plugin import WebPlugin

_CANNED_HTML = """
<html>
<head><title>Test Article</title></head>
<body>
<nav>Skip this navigation content</nav>
<article>
<h1>Test Article Headline</h1>
<p>This is the real article body text that should survive extraction.</p>
<p>It has multiple paragraphs of genuine content.</p>
</article>
<footer>Skip this footer content</footer>
</body>
</html>
"""


class _FakeWebSettings:
    def __init__(self, enabled=True, max_search_results=5, max_fetch_chars=4000):
        self.enabled = enabled
        self.max_search_results = max_search_results
        self.max_fetch_chars = max_fetch_chars


class _FakeSettings:
    def __init__(self, **kwargs):
        self.web = _FakeWebSettings(**kwargs)


class _FakeDDGS:
    def __init__(self, results=None, raise_error=False):
        self._results = results if results is not None else []
        self._raise_error = raise_error

    def text(self, query, max_results=5):
        if self._raise_error:
            raise RuntimeError("network unreachable")
        return self._results


def _tool(name: str):
    tools = {t.name: t for t in WebPlugin().tools()}
    return tools[name]


def test_tools_have_expected_safety_levels():
    tools = {t.name: t for t in WebPlugin().tools()}
    assert set(tools) == {"web_search", "fetch_url"}
    from bruce.automation.safety import SafetyLevel

    assert tools["web_search"].safety_level == SafetyLevel.READ_ONLY
    assert tools["fetch_url"].safety_level == SafetyLevel.READ_ONLY


async def test_web_search_disabled_returns_graceful_message(monkeypatch):
    monkeypatch.setattr(web_plugin, "get_settings", lambda: _FakeSettings(enabled=False))

    result = await _tool("web_search").handler(query="anything")

    assert "disabled" in result.lower()


async def test_web_search_includes_untrusted_prefix_and_formats_results(monkeypatch):
    monkeypatch.setattr(web_plugin, "get_settings", lambda: _FakeSettings())
    fake_results = [
        {"title": "Result One", "href": "https://example.com/1", "body": "snippet one"},
        {"title": "Result Two", "href": "https://example.com/2", "body": "snippet two"},
    ]
    monkeypatch.setattr(web_plugin, "DDGS", lambda: _FakeDDGS(results=fake_results))

    result = await _tool("web_search").handler(query="test query")

    assert result.startswith(web_plugin._UNTRUSTED_CONTENT_PREFIX)
    assert "Result One" in result
    assert "https://example.com/1" in result
    assert "snippet one" in result


async def test_web_search_reports_empty_results(monkeypatch):
    monkeypatch.setattr(web_plugin, "get_settings", lambda: _FakeSettings())
    monkeypatch.setattr(web_plugin, "DDGS", lambda: _FakeDDGS(results=[]))

    result = await _tool("web_search").handler(query="nothing matches this")

    assert "no results" in result.lower()


async def test_web_search_reports_error_on_exception_not_raise(monkeypatch):
    monkeypatch.setattr(web_plugin, "get_settings", lambda: _FakeSettings())
    monkeypatch.setattr(web_plugin, "DDGS", lambda: _FakeDDGS(raise_error=True))

    result = await _tool("web_search").handler(query="anything")

    assert "error" in result.lower()


async def test_fetch_url_disabled_returns_graceful_message(monkeypatch):
    monkeypatch.setattr(web_plugin, "get_settings", lambda: _FakeSettings(enabled=False))

    result = await _tool("fetch_url").handler(url="https://example.com")

    assert "disabled" in result.lower()


async def test_fetch_url_rejects_non_http_schemes(monkeypatch):
    monkeypatch.setattr(web_plugin, "get_settings", lambda: _FakeSettings())

    result = await _tool("fetch_url").handler(url="file:///etc/passwd")

    assert "only http/https" in result.lower()


async def test_fetch_url_extracts_real_text_from_canned_html(monkeypatch):
    monkeypatch.setattr(web_plugin, "get_settings", lambda: _FakeSettings())
    monkeypatch.setattr(web_plugin.trafilatura, "fetch_url", lambda url: _CANNED_HTML)

    result = await _tool("fetch_url").handler(url="https://example.com/article")

    assert result.startswith(web_plugin._UNTRUSTED_CONTENT_PREFIX)
    assert "Test Article Headline" in result
    assert "real article body text" in result
    # trafilatura's real extraction should have stripped nav/footer chrome
    assert "Skip this navigation" not in result
    assert "Skip this footer" not in result


async def test_fetch_url_truncates_to_max_fetch_chars(monkeypatch):
    monkeypatch.setattr(web_plugin, "get_settings", lambda: _FakeSettings(max_fetch_chars=50))
    monkeypatch.setattr(web_plugin.trafilatura, "fetch_url", lambda url: _CANNED_HTML)

    result = await _tool("fetch_url").handler(url="https://example.com/article")

    content_after_prefix = result[len(web_plugin._UNTRUSTED_CONTENT_PREFIX) :]
    assert len(content_after_prefix) <= 50


async def test_fetch_url_reports_error_when_download_fails(monkeypatch):
    monkeypatch.setattr(web_plugin, "get_settings", lambda: _FakeSettings())
    monkeypatch.setattr(web_plugin.trafilatura, "fetch_url", lambda url: None)

    result = await _tool("fetch_url").handler(url="https://example.com/does-not-resolve")

    assert "error" in result.lower()


async def test_fetch_url_reports_error_on_exception_not_raise(monkeypatch):
    def _raise(url):
        raise RuntimeError("boom")

    monkeypatch.setattr(web_plugin, "get_settings", lambda: _FakeSettings())
    monkeypatch.setattr(web_plugin.trafilatura, "fetch_url", _raise)

    result = await _tool("fetch_url").handler(url="https://example.com")

    assert "error" in result.lower()
