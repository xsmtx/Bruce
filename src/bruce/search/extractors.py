"""Plain-text extraction per file type. `extract_text` never raises — a
single unparseable file (corrupt PDF, password-protected Office doc, binary
masquerading as text) must never abort a directory scan; failures are
logged and treated as "nothing to index" for that file."""

from __future__ import annotations

from pathlib import Path

from bruce.core.logging import get_logger

logger = get_logger(__name__)

_TEXT_SUFFIXES = {
    ".py",
    ".md",
    ".txt",
    ".log",
    ".yaml",
    ".yml",
    ".json",
    ".toml",
    ".ini",
    ".cfg",
    ".js",
    ".ts",
    ".tsx",
    ".jsx",
    ".html",
    ".css",
    ".csv",
    ".sql",
    ".sh",
    ".ps1",
    ".xml",
    ".rst",
}

_DOCUMENT_SUFFIXES = {".pdf", ".docx", ".xlsx", ".pptx"}

SUPPORTED_SUFFIXES = _TEXT_SUFFIXES | _DOCUMENT_SUFFIXES  # cheap pre-filter for indexer.py


def extract_text(path: Path) -> str | None:
    suffix = path.suffix.lower()
    try:
        if suffix in _TEXT_SUFFIXES:
            return _extract_plain_text(path)
        if suffix == ".pdf":
            return _extract_pdf(path)
        if suffix == ".docx":
            return _extract_docx(path)
        if suffix == ".xlsx":
            return _extract_xlsx(path)
        if suffix == ".pptx":
            return _extract_pptx(path)
    except Exception:
        logger.exception("search_extract_failed", path=str(path))
        return None
    return None


def _extract_plain_text(path: Path) -> str:
    # Explicit UTF-8, not Path.read_text()'s platform default (a cp125x
    # codepage on Windows) — otherwise any non-ASCII text file silently
    # mojibakes instead of decoding correctly.
    return path.read_text(encoding="utf-8", errors="replace")


def _extract_pdf(path: Path) -> str:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def _extract_docx(path: Path) -> str:
    import docx

    document = docx.Document(str(path))
    parts = [p.text for p in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            parts.append(" ".join(cell.text for cell in row.cells))
    return "\n".join(parts)


def _extract_xlsx(path: Path) -> str:
    import openpyxl

    workbook = openpyxl.load_workbook(str(path), data_only=True, read_only=True)
    try:
        parts: list[str] = []
        for sheet in workbook.worksheets:
            for row in sheet.iter_rows(values_only=True):
                cells = [str(cell) for cell in row if cell is not None]
                if cells:
                    parts.append(" ".join(cells))
        return "\n".join(parts)
    finally:
        workbook.close()


def _extract_pptx(path: Path) -> str:
    from pptx import Presentation

    presentation = Presentation(str(path))
    parts: list[str] = []
    for slide in presentation.slides:
        for shape in slide.shapes:
            if shape.has_text_frame:
                parts.append(shape.text_frame.text)
    return "\n".join(parts)
