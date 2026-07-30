"""Simple character-bounded chunking. Deliberately not sentence/semantic-
aware for this slice — chunk boundaries may split mid-word, which is an
acceptable trade for keeping this predictable and dependency-free."""

from __future__ import annotations


def chunk_text(text: str, chunk_size: int = 1000, overlap: int = 100) -> list[str]:
    """Splits `text` (a decoded str — sliced by Unicode codepoint, not byte
    offset, so multi-byte characters are never split mid-sequence) into
    overlapping chunks. Returns an empty list for empty/whitespace-only text."""
    if not text or not text.strip():
        return []
    if overlap >= chunk_size:
        raise ValueError("overlap must be smaller than chunk_size")

    chunks: list[str] = []
    step = chunk_size - overlap
    start = 0
    length = len(text)
    while start < length:
        end = min(start + chunk_size, length)
        chunk = text[start:end]
        if chunk.strip():
            chunks.append(chunk)
        if end == length:
            break
        start += step
    return chunks
