"""Phase 1 Gate integration tests.

Gate 1 criteria:
  1a. A scanned PDF (< 50 extractable chars per page) triggers OCR at 300 dpi
      with languages ``fra+eng``; every page has ocr_used=True and >= 1 char.
  1b. A text-native PDF (>= 50 chars per page) skips OCR entirely; every page
      has ocr_used=False and >= 50 chars.
  1c. load_any() dispatches to PDFLoader for the .pdf extension.
  1d. data/samples/sample_scanned.pdf exists for the demo.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import fitz  # PyMuPDF
import pytest

from core.loaders.pdf import OCR_CHAR_THRESHOLD, PDFLoader
from core.models import DocType
from core.registry import load_any

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_OCR_MOCK_TEXT = "Page content from OCR scan text here."
_OCR_MOCK_CONFIDENCE = 0.9


def _make_scanned_pdf(tmp_path: Path, num_pages: int = 2) -> Path:
    """Return a PDF where every page contains a single digit (< 50 chars)."""
    doc = fitz.open()
    for i in range(num_pages):
        page = doc.new_page()
        page.insert_text((50, 100), str(i + 1), fontsize=12)
    path = tmp_path / "scanned.pdf"
    doc.save(str(path))
    doc.close()
    return path


def _make_text_pdf(tmp_path: Path, num_pages: int = 2) -> Path:
    """Return a PDF where every page has >= OCR_CHAR_THRESHOLD characters."""
    base = "abcdefghijklmnopqrstuvwxyz0123456789"
    rich_text = (base * 4)[:OCR_CHAR_THRESHOLD]  # exactly 50 chars — no OCR triggered
    doc = fitz.open()
    for _ in range(num_pages):
        page = doc.new_page()
        page.insert_text((50, 100), rich_text, fontsize=12)
    path = tmp_path / "textrich.pdf"
    doc.save(str(path))
    doc.close()
    return path


# ---------------------------------------------------------------------------
# Gate 1a — scanned PDF triggers OCR
# ---------------------------------------------------------------------------


def test_scanned_pdf_ocr_path(
    tmp_path: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Gate 1a: scanned PDF triggers OCR and all pages have >= 1 char."""
    pdf_path = _make_scanned_pdf(tmp_path, num_pages=2)
    loader = PDFLoader()

    with patch.object(
        PDFLoader,
        "_ocr_page",
        return_value=(_OCR_MOCK_TEXT, _OCR_MOCK_CONFIDENCE),
    ) as mock_ocr:
        doc = loader.load(pdf_path)

    # Document-level assertions
    assert len(doc.pages) >= 1

    # OCR was called once per page
    assert mock_ocr.call_count == len(doc.pages)

    # Every page must have ocr_used=True and at least 1 character
    for page in doc.pages:
        assert page.ocr_used is True, f"Page {page.number}: expected ocr_used=True"
        assert len(page.text.strip()) >= 1, (
            f"Page {page.number}: expected >= 1 non-whitespace char, got {page.text!r}"
        )


# ---------------------------------------------------------------------------
# Gate 1b — text-native PDF skips OCR
# ---------------------------------------------------------------------------


def test_text_native_pdf_no_ocr(
    tmp_path: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Gate 1b: text-native PDF does not trigger OCR, all pages have >= 50 chars."""
    pdf_path = _make_text_pdf(tmp_path, num_pages=2)
    loader = PDFLoader()

    # Replace _ocr_page with a function that raises if called
    def _ocr_must_not_be_called(page: object, page_number: int) -> tuple[str, float]:
        raise AssertionError(f"_ocr_page was called on page {page_number} but should not have been")

    monkeypatch.setattr(PDFLoader, "_ocr_page", _ocr_must_not_be_called)

    doc = loader.load(pdf_path)

    # Document-level assertions
    assert len(doc.pages) >= 1

    # Every page must have ocr_used=False and at least 50 characters
    for page in doc.pages:
        assert page.ocr_used is False, f"Page {page.number}: expected ocr_used=False"
        assert len(page.text.strip()) >= OCR_CHAR_THRESHOLD, (
            f"Page {page.number}: expected >= {OCR_CHAR_THRESHOLD} chars, "
            f"got {len(page.text.strip())}"
        )


# ---------------------------------------------------------------------------
# Gate 1c — load_any() dispatches to PDFLoader
# ---------------------------------------------------------------------------


def test_load_any_dispatches_to_pdf_loader(
    tmp_path: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """load_any() selects PDFLoader for the .pdf extension."""
    pdf_path = _make_text_pdf(tmp_path, num_pages=1)

    # Prevent real OCR from running (text-native PDF so OCR won't trigger,
    # but guard anyway for safety)
    monkeypatch.setattr(
        PDFLoader,
        "_ocr_page",
        lambda self, page, page_number: (_OCR_MOCK_TEXT, _OCR_MOCK_CONFIDENCE),
    )

    doc = load_any(pdf_path)

    assert doc.doc_type == DocType.pdf


# ---------------------------------------------------------------------------
# Gate 1d — sample scanned PDF exists on disk
# ---------------------------------------------------------------------------


def test_sample_scanned_pdf_exists() -> None:
    """data/samples/sample_scanned.pdf exists for the demo."""
    p = Path("data/samples/sample_scanned.pdf")
    assert p.exists(), (
        "Sample scanned PDF missing from data/samples/. "
        "Run: uv run python scripts/create_samples.py"
    )


# ---------------------------------------------------------------------------
# Gate 1e — real OCR on the scanned contract sample (no mocks)
# ---------------------------------------------------------------------------

from core.loaders.pdf import find_tesseract  # noqa: E402

KNOWN_WORDS = {
    1: ["SERVICE", "Nightshade", "invoices"],
    2: ["automatically", "terminate", "liability"],
    3: ["Confidentiality", "Non-compete", "jurisdiction"],
}


@pytest.mark.integration
@pytest.mark.skipif(find_tesseract() is None, reason="Tesseract is not installed")
def test_real_ocr_reads_known_words() -> None:
    """The scanned contract has no text layer; real Tesseract must read known words."""
    sample = Path(__file__).resolve().parents[2] / "data" / "samples" / "sample_scanned.pdf"
    document = PDFLoader().load(sample)
    assert [p.ocr_used for p in document.pages] == [True, True, True]
    for page in document.pages:
        assert page.confidence > 0.7, page.number
        for word in KNOWN_WORDS[page.number]:
            assert word.lower() in page.text.lower(), (page.number, word)
