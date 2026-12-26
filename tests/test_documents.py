"""Round trips exercise the installed document filters."""

from pathlib import Path
from zipfile import ZipFile

import pytest
from docx import Document

from file_converter.documents import convert_document, detect_document

SAMPLE = Path(__file__).parent.parent / "samples/sample_document.docx"


def test_office_round_trip_keeps_table_text(tmp_path: Path) -> None:
    intermediate = tmp_path / "draft.odt"
    output = tmp_path / "copy.docx"
    convert_document(SAMPLE, "docx", "odt", intermediate, 30)
    assert detect_document(intermediate, "wrong.docx") == "odt"
    convert_document(intermediate, "odt", "docx", output, 30)
    assert Document(str(output)).tables[0].cell(1, 1).text == "LibreOffice headless"


def test_tabular_import_preserves_text_and_disables_formulas(tmp_path: Path) -> None:
    source = tmp_path / "table.tsv"
    source.write_text("label\tvalue\n=1+1\t003\n", encoding="utf-8")
    output = tmp_path / "table.xlsx"
    convert_document(source, "tsv", "xlsx", output, 30)
    with ZipFile(output) as workbook:
        strings = workbook.read("xl/sharedStrings.xml")
        assert b"=1+1" in strings
        assert b"003" in strings


def test_markdown_epub_round_trip_keeps_unicode(tmp_path: Path) -> None:
    source = tmp_path / "input.md"
    source.write_text("# A report\n\n**Caf\u00e9** \u2014 \u0451\n", encoding="utf-8")
    book = tmp_path / "result.epub"
    convert_document(source, "md", "epub", book, 30)
    assert detect_document(book, book.name) == "epub"
    output = tmp_path / "result.txt"
    convert_document(book, "epub", "txt", output, 30)
    assert "Caf\u00e9 \u2014 \u0451" in output.read_text(encoding="utf-8")


@pytest.mark.parametrize("data", [b"\x00binary", b"text\xff", b"stuff\x01"])
def test_invalid_text_is_not_accepted(tmp_path: Path, data: bytes) -> None:
    source = tmp_path / "sample.txt"
    source.write_bytes(data)
    assert detect_document(source, source.name) is None


def test_docx_text_keeps_table_and_unicode(tmp_path: Path) -> None:
    output = tmp_path / "draft.txt"
    convert_document(SAMPLE, "docx", "txt", output, 30)
    text = output.read_text(encoding="utf-8")
    assert "расчёт" in text and "LibreOffice headless" in text
