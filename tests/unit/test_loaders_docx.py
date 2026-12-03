"""Unit tests for core/loaders/docx.py.

Synthetic DOCX files are created in-memory using python-docx so no external
fixtures or real files are needed.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import docx
import docx.enum.text
import pytest

from core.exceptions import LoaderError
from core.loaders.docx import DOCXLoader
from core.models import DocType

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def make_docx(tmp_path: Path, paragraphs: list[dict]) -> Path:
    """Create a DOCX file at ``tmp_path / "test.docx"``.

    Args:
        tmp_path: Pytest-provided temporary directory.
        paragraphs: Each dict may contain:
            ``text`` (str), ``style`` (str), ``page_break`` (bool), or
            ``table`` (list[list[str]]) to insert a table row instead.

    Returns:
        Path to the created ``.docx`` file.
    """
    doc = docx.Document()
    path = tmp_path / "test.docx"
    for item in paragraphs:
        if "table" in item:
            rows = item["table"]
            t = doc.add_table(rows=len(rows), cols=len(rows[0]))
            for r_idx, row in enumerate(rows):
                for c_idx, cell_text in enumerate(row):
                    t.cell(r_idx, c_idx).text = cell_text
        else:
            style = item.get("style", "Normal")
            para = doc.add_paragraph(item.get("text", ""), style=style)
            if item.get("page_break"):
                run = para.add_run()
                run.add_break(docx.enum.text.WD_BREAK.PAGE)
    doc.save(str(path))
    return path


# ---------------------------------------------------------------------------
# Basic loading
# ---------------------------------------------------------------------------


class TestBasicLoading:
    """Verify Document-level fields populated by DOCXLoader.load()."""

    def test_single_paragraph_produces_one_page(self, tmp_path: Path) -> None:
        """A DOCX with a single paragraph yields exactly one Page."""
        path = make_docx(tmp_path, [{"text": "Hello world"}])
        loader = DOCXLoader()
        doc = loader.load(path)
        assert len(doc.pages) == 1

    def test_doc_type_is_docx(self, tmp_path: Path) -> None:
        """doc_type must be DocType.docx."""
        path = make_docx(tmp_path, [{"text": "Hello"}])
        doc = DOCXLoader().load(path)
        assert doc.doc_type == DocType.docx

    def test_filename_matches_file(self, tmp_path: Path) -> None:
        """Document.filename must equal the file's name."""
        path = make_docx(tmp_path, [{"text": "Hello"}])
        doc = DOCXLoader().load(path)
        assert doc.filename == path.name

    def test_document_id_is_sha256_of_file_bytes(self, tmp_path: Path) -> None:
        """Document.id must be the lowercase SHA-256 hex of the raw file bytes."""
        path = make_docx(tmp_path, [{"text": "Hello"}])
        expected = hashlib.sha256(path.read_bytes()).hexdigest()
        doc = DOCXLoader().load(path)
        assert doc.id == expected

    def test_all_pages_have_no_ocr(self, tmp_path: Path) -> None:
        """Every page must have ocr_used=False and confidence=1.0."""
        path = make_docx(
            tmp_path,
            [
                {"text": "Page one"},
                {"text": "break", "page_break": True},
                {"text": "Page two"},
            ],
        )
        doc = DOCXLoader().load(path)
        for page in doc.pages:
            assert page.ocr_used is False
            assert page.confidence == 1.0


# ---------------------------------------------------------------------------
# Page boundaries
# ---------------------------------------------------------------------------


class TestPageBoundaries:
    """Verify that page breaks split output into the correct number of pages."""

    def test_explicit_page_break_produces_two_pages(self, tmp_path: Path) -> None:
        """An explicit WD_BREAK.PAGE must split the document into two Pages."""
        path = make_docx(
            tmp_path,
            [
                {"text": "First page content"},
                {"text": "separator", "page_break": True},
                {"text": "Second page content"},
            ],
        )
        doc = DOCXLoader().load(path)
        assert len(doc.pages) == 2

    def test_no_page_break_produces_one_page(self, tmp_path: Path) -> None:
        """Multiple paragraphs with no page break yield exactly one Page."""
        path = make_docx(
            tmp_path,
            [
                {"text": "Alpha"},
                {"text": "Beta"},
                {"text": "Gamma"},
            ],
        )
        doc = DOCXLoader().load(path)
        assert len(doc.pages) == 1

    def test_page_numbers_are_one_based_and_sequential(self, tmp_path: Path) -> None:
        """Pages must be numbered 1, 2, 3 in order."""
        path = make_docx(
            tmp_path,
            [
                {"text": "P1"},
                {"text": "x", "page_break": True},
                {"text": "P2"},
                {"text": "y", "page_break": True},
                {"text": "P3"},
            ],
        )
        doc = DOCXLoader().load(path)
        assert len(doc.pages) == 3
        assert [p.number for p in doc.pages] == [1, 2, 3]


# ---------------------------------------------------------------------------
# Heading metadata
# ---------------------------------------------------------------------------


class TestHeadingMetadata:
    """Verify heading_level metadata extraction."""

    def test_heading1_sets_metadata(self, tmp_path: Path) -> None:
        """'Heading 1' paragraph sets metadata['heading_level'] to '1'."""
        path = make_docx(tmp_path, [{"text": "Introduction", "style": "Heading 1"}])
        doc = DOCXLoader().load(path)
        assert doc.pages[0].metadata.get("heading_level") == "1"

    def test_heading2_sets_metadata(self, tmp_path: Path) -> None:
        """'Heading 2' paragraph sets metadata['heading_level'] to '2'."""
        path = make_docx(tmp_path, [{"text": "Section", "style": "Heading 2"}])
        doc = DOCXLoader().load(path)
        assert doc.pages[0].metadata.get("heading_level") == "2"

    def test_normal_paragraph_has_no_heading_level(self, tmp_path: Path) -> None:
        """A page with only Normal paragraphs must not have heading_level in metadata."""
        path = make_docx(tmp_path, [{"text": "Plain text", "style": "Normal"}])
        doc = DOCXLoader().load(path)
        assert "heading_level" not in doc.pages[0].metadata

    def test_only_first_heading_is_recorded(self, tmp_path: Path) -> None:
        """When two headings appear on the same page, only the first is recorded."""
        path = make_docx(
            tmp_path,
            [
                {"text": "Main heading", "style": "Heading 1"},
                {"text": "Sub heading", "style": "Heading 2"},
            ],
        )
        doc = DOCXLoader().load(path)
        assert doc.pages[0].metadata.get("heading_level") == "1"


# ---------------------------------------------------------------------------
# Tables
# ---------------------------------------------------------------------------


class TestTables:
    """Verify that table content is included in page text."""

    def test_table_text_is_tab_separated(self, tmp_path: Path) -> None:
        """A 2×2 table must appear in page text with tabs between cells."""
        path = make_docx(
            tmp_path,
            [{"table": [["A", "B"], ["C", "D"]]}],
        )
        doc = DOCXLoader().load(path)
        page_text = doc.pages[0].text
        assert "A\tB" in page_text
        assert "C\tD" in page_text

    def test_table_included_before_page_break(self, tmp_path: Path) -> None:
        """A table before a page break must appear on page 1, not page 2."""
        path = make_docx(
            tmp_path,
            [
                {"table": [["Cell1", "Cell2"]]},
                {"text": "break", "page_break": True},
                {"text": "Second page"},
            ],
        )
        doc = DOCXLoader().load(path)
        assert len(doc.pages) == 2
        assert "Cell1" in doc.pages[0].text
        assert "Cell1" not in doc.pages[1].text


# ---------------------------------------------------------------------------
# Text content
# ---------------------------------------------------------------------------


class TestTextContent:
    """Verify that paragraph text is correctly collected into pages."""

    def test_multiple_paragraphs_all_present_on_same_page(self, tmp_path: Path) -> None:
        """All paragraphs on one page must appear in page.text."""
        path = make_docx(
            tmp_path,
            [
                {"text": "First paragraph"},
                {"text": "Second paragraph"},
                {"text": "Third paragraph"},
            ],
        )
        doc = DOCXLoader().load(path)
        assert len(doc.pages) == 1
        text = doc.pages[0].text
        assert "First paragraph" in text
        assert "Second paragraph" in text
        assert "Third paragraph" in text


# ---------------------------------------------------------------------------
# Error handling
# ---------------------------------------------------------------------------


class TestErrorHandling:
    """Verify that the loader raises appropriate errors on bad input."""

    def test_nonexistent_file_raises(self, tmp_path: Path) -> None:
        """Loading a path that does not exist must raise LoaderError or FileNotFoundError."""
        missing = tmp_path / "ghost.docx"
        loader = DOCXLoader()
        with pytest.raises((LoaderError, FileNotFoundError)):
            loader.load(missing)

    def test_invalid_docx_raises_loader_error(self, tmp_path: Path) -> None:
        """A file with invalid DOCX bytes must raise LoaderError."""
        bad_file = tmp_path / "bad.docx"
        bad_file.write_bytes(b"this is not a valid docx file at all")
        loader = DOCXLoader()
        with pytest.raises(LoaderError):
            loader.load(bad_file)
