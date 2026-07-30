"""news_plugin tests monkeypatch `feedparser.parse` to ignore its URL
argument and instead parse a real, hand-written RSS XML fixture string via
the real `feedparser.parse(xml_string)` — feedparser accepts raw strings
directly (verified live during design), so real feed-parsing logic is
exercised end to end with no network."""

from __future__ import annotations

import feedparser

from bruce.plugins.builtin import news_plugin
from bruce.plugins.builtin.news_plugin import NewsPlugin

_FEED_A = """<?xml version="1.0"?>
<rss version="2.0">
<channel>
<title>Feed A</title>
<item>
  <title>Older story from A</title>
  <link>https://a.example.com/old</link>
  <description>&lt;p&gt;Summary with &lt;b&gt;HTML&lt;/b&gt; markup.&lt;/p&gt;</description>
  <pubDate>Mon, 01 Jan 2024 09:00:00 GMT</pubDate>
</item>
<item>
  <title>Newer story from A</title>
  <link>https://a.example.com/new</link>
  <description>Plain text summary.</description>
  <pubDate>Wed, 03 Jan 2024 09:00:00 GMT</pubDate>
</item>
</channel>
</rss>
"""

_FEED_B = """<?xml version="1.0"?>
<rss version="2.0">
<channel>
<title>Feed B</title>
<item>
  <title>Newest story from B</title>
  <link>https://b.example.com/newest</link>
  <description>From feed B.</description>
  <pubDate>Thu, 04 Jan 2024 09:00:00 GMT</pubDate>
</item>
</channel>
</rss>
"""

_FEEDS_BY_URL = {"https://a.example.com/rss": _FEED_A, "https://b.example.com/rss": _FEED_B}


_real_parse = feedparser.parse  # captured before any monkeypatching, since
# feedparser.parse is a single shared module attribute — patching
# news_plugin.feedparser.parse also changes what a fake calling
# feedparser.parse(...) itself would resolve to.


def _fake_parse(url):
    return _real_parse(_FEEDS_BY_URL[url])


class _FakeNewsSettings:
    def __init__(self, enabled=True, feed_urls=None, max_headlines=8):
        self.enabled = enabled
        self.feed_urls = feed_urls if feed_urls is not None else list(_FEEDS_BY_URL)
        self.max_headlines = max_headlines


class _FakeSettings:
    def __init__(self, **kwargs):
        self.news = _FakeNewsSettings(**kwargs)


def _tool():
    return NewsPlugin().tools()[0]


def test_tool_has_expected_safety_level():
    from bruce.automation.safety import SafetyLevel

    tool = _tool()
    assert tool.name == "get_news_headlines"
    assert tool.safety_level == SafetyLevel.READ_ONLY


async def test_disabled_returns_graceful_message(monkeypatch):
    monkeypatch.setattr(news_plugin, "get_settings", lambda: _FakeSettings(enabled=False))

    result = await _tool().handler()

    assert "disabled" in result.lower()


async def test_no_feeds_configured_returns_graceful_message(monkeypatch):
    monkeypatch.setattr(news_plugin, "get_settings", lambda: _FakeSettings(feed_urls=[]))

    result = await _tool().handler()

    assert "no news feeds" in result.lower()


async def test_headlines_merged_and_sorted_newest_first_across_feeds(monkeypatch):
    monkeypatch.setattr(news_plugin, "get_settings", lambda: _FakeSettings())
    monkeypatch.setattr(news_plugin.feedparser, "parse", _fake_parse)

    result = await _tool().handler()

    assert result.startswith(news_plugin._UNTRUSTED_CONTENT_PREFIX)
    newest_pos = result.find("Newest story from B")
    newer_pos = result.find("Newer story from A")
    older_pos = result.find("Older story from A")
    assert -1 < newest_pos < newer_pos < older_pos


async def test_html_stripped_from_summary(monkeypatch):
    monkeypatch.setattr(news_plugin, "get_settings", lambda: _FakeSettings())
    monkeypatch.setattr(news_plugin.feedparser, "parse", _fake_parse)

    result = await _tool().handler()

    assert "Summary with HTML markup." in result
    assert "<b>" not in result
    assert "<p>" not in result


async def test_respects_max_headlines(monkeypatch):
    monkeypatch.setattr(news_plugin, "get_settings", lambda: _FakeSettings(max_headlines=1))
    monkeypatch.setattr(news_plugin.feedparser, "parse", _fake_parse)

    result = await _tool().handler()

    assert "Newest story from B" in result
    assert "Newer story from A" not in result
    assert "Top 1 headline" in result


async def test_one_feed_failing_does_not_block_the_others(monkeypatch):
    def _parse_with_one_broken(url):
        if url == "https://a.example.com/rss":
            raise RuntimeError("network unreachable")
        return _real_parse(_FEEDS_BY_URL[url])

    monkeypatch.setattr(news_plugin, "get_settings", lambda: _FakeSettings())
    monkeypatch.setattr(news_plugin.feedparser, "parse", _parse_with_one_broken)

    result = await _tool().handler()

    assert "Newest story from B" in result
    assert "Older story from A" not in result
