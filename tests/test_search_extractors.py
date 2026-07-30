"""Extractor tests: real tiny fixture files per type, built with the same
library used to read them (python-docx/openpyxl/python-pptx can all write,
not just read). The PDF fixture is a hand-built minimal single-page PDF
with correctly computed xref offsets, since pypdf itself has no simple
"write some text" API.
"""

from __future__ import annotations

from pathlib import Path

from bruce.search.extractors import extract_text


def _make_minimal_pdf(text: str) -> bytes:
    objects = [
        b"<</Type/Catalog/Pages 2 0 R>>",
        b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
        b"<</Type/Page/Parent 2 0 R/Resources<</Font<</F1 4 0 R>>>>"
        b"/MediaBox[0 0 612 792]/Contents 5 0 R>>",
        b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",
    ]
    stream = f"BT /F1 24 Tf 100 700 Td ({text}) Tj ET".encode()
    objects.append(
        b"<</Length " + str(len(stream)).encode() + b">>\nstream\n" + stream + b"\nendstream"
    )

    buf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for i, obj in enumerate(objects, start=1):
        offsets.append(len(buf))
        buf += f"{i} 0 obj".encode() + b"\n" + obj + b"\nendobj\n"

    xref_offset = len(buf)
    buf += f"xref\n0 {len(objects) + 1}\n".encode()
    buf += b"0000000000 65535 f \n"
    for off in offsets[1:]:
        buf += f"{off:010d} 00000 n \n".encode()
    buf += f"trailer<</Size {len(objects) + 1}/Root 1 0 R>>\n".encode()
    buf += f"startxref\n{xref_offset}\n%%EOF".encode()
    return bytes(buf)


def test_extracts_plain_text_file(tmp_path: Path):
    path = tmp_path / "notes.txt"
    path.write_text("hello from a text file", encoding="utf-8")
    assert extract_text(path) == "hello from a text file"


def test_extracts_plain_text_file_with_non_ascii_content(tmp_path: Path):
    path = tmp_path / "notes.md"
    path.write_text("café, naïve, 日本語", encoding="utf-8")
    assert extract_text(path) == "café, naïve, 日本語"


def test_extracts_pdf_text(tmp_path: Path):
    path = tmp_path / "doc.pdf"
    path.write_bytes(_make_minimal_pdf("Hello PDF"))
    result = extract_text(path)
    assert result is not None
    assert "Hello PDF" in result


def test_extracts_docx_text(tmp_path: Path):
    import docx

    path = tmp_path / "doc.docx"
    document = docx.Document()
    document.add_paragraph("Hello from a Word document")
    table = document.add_table(rows=1, cols=1)
    table.rows[0].cells[0].text = "table cell text"
    document.save(str(path))

    result = extract_text(path)
    assert result is not None
    assert "Hello from a Word document" in result
    assert "table cell text" in result


def test_extracts_xlsx_text(tmp_path: Path):
    import openpyxl

    path = tmp_path / "sheet.xlsx"
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet["A1"] = "spreadsheet cell text"
    workbook.save(str(path))

    result = extract_text(path)
    assert result is not None
    assert "spreadsheet cell text" in result


def test_extracts_pptx_text(tmp_path: Path):
    from pptx import Presentation
    from pptx.util import Inches

    path = tmp_path / "slides.pptx"
    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[6])
    textbox = slide.shapes.add_textbox(Inches(1), Inches(1), Inches(4), Inches(1))
    textbox.text_frame.text = "slide text content"
    presentation.save(str(path))

    result = extract_text(path)
    assert result is not None
    assert "slide text content" in result


def test_unrecognized_extension_returns_none(tmp_path: Path):
    path = tmp_path / "data.bin"
    path.write_bytes(b"\x00\x01\x02\x03")
    assert extract_text(path) is None


def test_corrupt_pdf_returns_none_instead_of_raising(tmp_path: Path):
    path = tmp_path / "corrupt.pdf"
    path.write_bytes(b"this is not a real pdf file at all")
    assert extract_text(path) is None
