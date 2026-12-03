"""Unit tests for core/loaders/pdf.py.

Synthetic PDFs are created in memory using PyMuPDF so no real files are needed.
Tesseract is never invoked — the _ocr_page method is patched for all OCR tests.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from unittest.mock import MagicMock

import fitz
import pytest

from core.exceptions import DocumentLoadError
from core.loaders.pdf import OCR_CHAR_THRESHOLD, PDFLoader
from core.models import DocType

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def make_text_pdf(tmp_path: Path, text_per_page: list[str]) -> Path:
    """Create a PDF where each item in text_per_page becomes one page.

    Args:
        tmp_path: Pytest-provided temporary directory.
        text_per_page: Text to insert on each page (one entry per page).

    Returns:
        Path to the saved PDF file.
    """
    doc = fitz.open()
    for text in text_per_page:
        page = doc.new_page()
        page.insert_text((50, 100), text, fontsize=12)
    path = tmp_path / "test.pdf"
    doc.save(str(path))
    doc.close()
    return path


def make_rich_text(length: int = OCR_CHAR_THRESHOLD) -> str:
    """Return a string of exactly `length` alphanumeric characters."""
    base = "abcdefghijklmnopqrstuvwxyz0123456789"
    return (base * (length // len(base) + 1))[:length]


@pytest.fixture
def loader() -> PDFLoader:
    """Return a fresh PDFLoader instance."""
    return PDFLoader()


# ---------------------------------------------------------------------------
# Basic loading
# ---------------------------------------------------------------------------


class TestBasicLoading:
    def test_one_page_text_rich_produces_one_page(self, tmp_path: Path, loader: PDFLoader) -> None:
        text = make_rich_text(OCR_CHAR_THRESHOLD)
        path = make_text_pdf(tmp_path, [text])
        doc = loader.load(path)
        assert len(doc.pages) == 1

    def test_one_page_ocr_not_used(self, tmp_path: Path, loader: PDFLoader) -> None:
        text = make_rich_text(OCR_CHAR_THRESHOLD)
        path = make_text_pdf(tmp_path, [text])
        doc = loader.load(path)
        assert doc.pages[0].ocr_used is False

    def test_one_page_confidence_is_1(self, tmp_path: Path, loader: PDFLoader) -> None:
        text = make_rich_text(OCR_CHAR_THRESHOLD)
        path = make_text_pdf(tmp_path, [text])
        doc = loader.load(path)
        assert doc.pages[0].confidence == 1.0

    def test_two_pages_produces_two_pages(self, tmp_path: Path, loader: PDFLoader) -> None:
        text = make_rich_text(OCR_CHAR_THRESHOLD)
        path = make_text_pdf(tmp_path, [text, text])
        doc = loader.load(path)
        assert len(doc.pages) == 2

    def test_two_pages_numbers_are_1_and_2(self, tmp_path: Path, loader: PDFLoader) -> None:
        text = make_rich_text(OCR_CHAR_THRESHOLD)
        path = make_text_pdf(tmp_path, [text, text])
        doc = loader.load(path)
        assert doc.pages[0].number == 1
        assert doc.pages[1].number == 2

    def test_doc_type_is_pdf(self, tmp_path: Path, loader: PDFLoader) -> None:
        text = make_rich_text(OCR_CHAR_THRESHOLD)
        path = make_text_pdf(tmp_path, [text])
        doc = loader.load(path)
        assert doc.doc_type == DocType.pdf

    def test_filename_matches_file_name(self, tmp_path: Path, loader: PDFLoader) -> None:
        text = make_rich_text(OCR_CHAR_THRESHOLD)
        path = make_text_pdf(tmp_path, [text])
        doc = loader.load(path)
        assert doc.filename == path.name

    def test_document_id_is_sha256_of_raw_bytes(self, tmp_path: Path, loader: PDFLoader) -> None:
        text = make_rich_text(OCR_CHAR_THRESHOLD)
        path = make_text_pdf(tmp_path, [text])
        expected_id = hashlib.sha256(path.read_bytes()).hexdigest()
        doc = loader.load(path)
        assert doc.id == expected_id


# ---------------------------------------------------------------------------
# OCR trigger logic
# ---------------------------------------------------------------------------


class TestOCRTrigger:
    def test_short_text_calls_ocr_page(
        self, tmp_path: Path, loader: PDFLoader, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A page with text shorter than OCR_CHAR_THRESHOLD triggers _ocr_page."""
        ocr_mock = MagicMock(return_value=("ocr text", 0.9))
        monkeypatch.setattr(PDFLoader, "_ocr_page", ocr_mock)

        short_text = make_rich_text(OCR_CHAR_THRESHOLD - 1)
        path = make_text_pdf(tmp_path, [short_text])
        loader.load(path)

        ocr_mock.assert_called_once()

    def test_text_exactly_50_chars_does_not_call_ocr(
        self, tmp_path: Path, loader: PDFLoader, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A page with exactly 50 stripped chars must not trigger OCR."""
        ocr_mock = MagicMock(return_value=("ocr text", 0.9))
        monkeypatch.setattr(PDFLoader, "_ocr_page", ocr_mock)

        # We need a page whose get_text().strip() is exactly 50 chars.
        # Insert text long enough so PyMuPDF returns >= 50 stripped chars;
        # pass a string of exactly OCR_CHAR_THRESHOLD chars.
        text = make_rich_text(OCR_CHAR_THRESHOLD)
        path = make_text_pdf(tmp_path, [text])

        # Verify via _needs_ocr directly first (unit-level)
        assert loader._needs_ocr(text) is False

        loader.load(path)
        ocr_mock.assert_not_called()

    def test_text_exactly_49_chars_calls_ocr(
        self, tmp_path: Path, loader: PDFLoader, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A page with exactly 49 stripped chars must trigger OCR."""
        ocr_mock = MagicMock(return_value=("ocr text", 0.9))
        monkeypatch.setattr(PDFLoader, "_ocr_page", ocr_mock)

        short_text = make_rich_text(OCR_CHAR_THRESHOLD - 1)
        path = make_text_pdf(tmp_path, [short_text])

        # Verify via _needs_ocr directly first (unit-level)
        assert loader._needs_ocr(short_text) is True

        loader.load(path)
        ocr_mock.assert_called_once()

    def test_ocr_page_sets_ocr_used_true(
        self, tmp_path: Path, loader: PDFLoader, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """After OCR, the Page has ocr_used=True."""
        monkeypatch.setattr(PDFLoader, "_ocr_page", MagicMock(return_value=("ocr text", 0.85)))
        short_text = make_rich_text(OCR_CHAR_THRESHOLD - 1)
        path = make_text_pdf(tmp_path, [short_text])
        doc = loader.load(path)
        assert doc.pages[0].ocr_used is True

    def test_ocr_page_sets_confidence_from_mock(
        self, tmp_path: Path, loader: PDFLoader, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """After OCR, confidence matches the value returned by the mock."""
        monkeypatch.setattr(PDFLoader, "_ocr_page", MagicMock(return_value=("ocr text", 0.85)))
        short_text = make_rich_text(OCR_CHAR_THRESHOLD - 1)
        path = make_text_pdf(tmp_path, [short_text])
        doc = loader.load(path)
        assert doc.pages[0].confidence == pytest.approx(0.85)


# ---------------------------------------------------------------------------
# OCR path results
# ---------------------------------------------------------------------------


class TestOCRPathResults:
    def test_ocr_text_and_confidence_propagate_to_page(
        self, tmp_path: Path, loader: PDFLoader, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """When _ocr_page returns ('ocr text', 0.85), Page reflects both values."""
        monkeypatch.setattr(PDFLoader, "_ocr_page", MagicMock(return_value=("ocr text", 0.85)))
        short_text = make_rich_text(OCR_CHAR_THRESHOLD - 1)
        path = make_text_pdf(tmp_path, [short_text])
        doc = loader.load(path)
        page = doc.pages[0]
        assert page.text == "ocr text"
        assert page.ocr_used is True
        assert page.confidence == pytest.approx(0.85)


# ---------------------------------------------------------------------------
# Error handling
# ---------------------------------------------------------------------------


class TestErrorHandling:
    def test_nonexistent_file_raises_load_error(self, tmp_path: Path, loader: PDFLoader) -> None:
        """Loading a path that doesn't exist raises DocumentLoadError or FileNotFoundError.

        The loader calls path.read_bytes() before fitz.open(), so the OS
        raises FileNotFoundError before the loader's own wrapping try/except
        has a chance to catch it.  Both exception types indicate the same
        condition and are acceptable here.
        """
        missing = tmp_path / "ghost.pdf"
        with pytest.raises((DocumentLoadError, FileNotFoundError)):
            loader.load(missing)

    def test_invalid_pdf_raises_document_load_error(
        self, tmp_path: Path, loader: PDFLoader
    ) -> None:
        """Loading a file with non-PDF content raises DocumentLoadError."""
        bad_pdf = tmp_path / "not_a_pdf.pdf"
        bad_pdf.write_bytes(b"this is not a PDF file at all")
        with pytest.raises(DocumentLoadError):
            loader.load(bad_pdf)


# ---------------------------------------------------------------------------
# Multi-page mix (text + OCR)
# ---------------------------------------------------------------------------


class TestMultiPageMix:
    def test_first_page_no_ocr_second_page_ocr(
        self, tmp_path: Path, loader: PDFLoader, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Page 1 has rich text (no OCR), page 2 is sparse (OCR triggered)."""
        ocr_mock = MagicMock(return_value=("ocr result", 0.75))
        monkeypatch.setattr(PDFLoader, "_ocr_page", ocr_mock)

        rich = make_rich_text(OCR_CHAR_THRESHOLD)
        sparse = make_rich_text(OCR_CHAR_THRESHOLD - 1)
        path = make_text_pdf(tmp_path, [rich, sparse])
        doc = loader.load(path)

        assert len(doc.pages) == 2
        assert doc.pages[0].ocr_used is False
        assert doc.pages[0].confidence == 1.0
        assert doc.pages[1].ocr_used is True
        assert doc.pages[1].confidence == pytest.approx(0.75)

    def test_ocr_called_exactly_once_in_mixed_pdf(
        self, tmp_path: Path, loader: PDFLoader, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """_ocr_page is called once (only for the sparse page)."""
        ocr_mock = MagicMock(return_value=("ocr result", 0.75))
        monkeypatch.setattr(PDFLoader, "_ocr_page", ocr_mock)

        rich = make_rich_text(OCR_CHAR_THRESHOLD)
        sparse = make_rich_text(OCR_CHAR_THRESHOLD - 1)
        path = make_text_pdf(tmp_path, [rich, sparse])
        loader.load(path)

        assert ocr_mock.call_count == 1


# ---------------------------------------------------------------------------
# _needs_ocr unit tests (pure logic, no I/O)
# ---------------------------------------------------------------------------


class TestNeedsOCR:
    def test_empty_string_needs_ocr(self, loader: PDFLoader) -> None:
        assert loader._needs_ocr("") is True

    def test_whitespace_only_needs_ocr(self, loader: PDFLoader) -> None:
        assert loader._needs_ocr("   \n\t  ") is True

    def test_49_chars_needs_ocr(self, loader: PDFLoader) -> None:
        assert loader._needs_ocr("a" * 49) is True

    def test_50_chars_does_not_need_ocr(self, loader: PDFLoader) -> None:
        assert loader._needs_ocr("a" * 50) is False

    def test_100_chars_does_not_need_ocr(self, loader: PDFLoader) -> None:
        assert loader._needs_ocr("a" * 100) is False

    def test_49_chars_padded_with_whitespace_needs_ocr(self, loader: PDFLoader) -> None:
        # The loader strips before measuring, so "   " + 49 chars is still < 50
        assert loader._needs_ocr("   " + "a" * 49) is True

    def test_50_chars_padded_with_whitespace_does_not_need_ocr(self, loader: PDFLoader) -> None:
        assert loader._needs_ocr("   " + "a" * 50) is False
