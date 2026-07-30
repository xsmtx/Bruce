from __future__ import annotations

import pytest

from bruce.search.chunking import chunk_text


def test_empty_text_returns_no_chunks():
    assert chunk_text("") == []


def test_whitespace_only_text_returns_no_chunks():
    assert chunk_text("   \n\t  ") == []


def test_short_text_returns_single_chunk():
    assert chunk_text("hello world", chunk_size=1000, overlap=100) == ["hello world"]


def test_long_text_splits_with_expected_boundary_lengths():
    text = "a" * 2500
    chunks = chunk_text(text, chunk_size=1000, overlap=100)
    assert [len(c) for c in chunks] == [1000, 1000, 700]


def test_consecutive_chunks_overlap_by_configured_amount():
    text = "".join(str(i % 10) for i in range(2500))
    chunks = chunk_text(text, chunk_size=1000, overlap=100)
    assert chunks[0][-100:] == chunks[1][:100]
    assert chunks[1][-100:] == chunks[2][:100]


def test_overlap_greater_or_equal_to_chunk_size_raises():
    with pytest.raises(ValueError):
        chunk_text("some text", chunk_size=100, overlap=100)


def test_multibyte_unicode_characters_not_split_mid_codepoint():
    # Codepoint-based slicing: each emoji is one Python str element, so a
    # chunk boundary can never land "inside" a multi-byte character and
    # produce a decoding error or a mangled glyph.
    text = "\U0001f600" * 1500  # grinning face emoji, well outside the BMP
    chunks = chunk_text(text, chunk_size=1000, overlap=100)
    for chunk in chunks:
        assert all(ch == "\U0001f600" for ch in chunk)
    assert "".join(chunks)[:1000] == text[:1000]
