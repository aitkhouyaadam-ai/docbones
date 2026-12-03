"""Unit tests for core/models.py.

Covers every validator and every public method on all six model classes:
DocType, Page, Chunk, Document, Citation, AnswerWithCitations.
"""

from __future__ import annotations

import hashlib

import pytest
from pydantic import ValidationError

from core.models import (
    AnswerWithCitations,
    Chunk,
    Citation,
    DocType,
    Document,
    Page,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def make_valid_doc_id() -> str:
    """Return the SHA-256 hex digest of b'test' (a stable 64-char lowercase hex)."""
    return hashlib.sha256(b"test").hexdigest()


def make_valid_page(number: int = 1, text: str = "hello", ocr_used: bool = False) -> Page:
    return Page(number=number, text=text, ocr_used=ocr_used, confidence=1.0)


def make_valid_chunk(**overrides: object) -> Chunk:
    defaults: dict[str, object] = {
        "doc_id": "doc-123",
        "page": 1,
        "text": "Some chunk text.",
        "metadata": {"doc_id": "doc-123", "page": "1", "doc_type": "pdf"},
    }
    defaults.update(overrides)
    return Chunk(**defaults)  # type: ignore[arg-type]


def make_valid_document(**overrides: object) -> Document:
    defaults: dict[str, object] = {
        "id": make_valid_doc_id(),
        "filename": "report.pdf",
        "doc_type": DocType.pdf,
        "pages": [make_valid_page()],
    }
    defaults.update(overrides)
    return Document(**defaults)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# DocType
# ---------------------------------------------------------------------------


class TestDocType:
    def test_all_four_values_exist(self) -> None:
        assert DocType.pdf is not None
        assert DocType.docx is not None
        assert DocType.xlsx is not None
        assert DocType.csv is not None

    def test_string_enum_pdf(self) -> None:
        assert DocType.pdf == "pdf"

    def test_string_enum_docx(self) -> None:
        assert DocType.docx == "docx"

    def test_string_enum_xlsx(self) -> None:
        assert DocType.xlsx == "xlsx"

    def test_string_enum_csv(self) -> None:
        assert DocType.csv == "csv"

    def test_is_str(self) -> None:
        assert isinstance(DocType.pdf, str)


# ---------------------------------------------------------------------------
# Page
# ---------------------------------------------------------------------------


class TestPage:
    def test_valid_construction(self) -> None:
        page = Page(number=1, text="Some text", ocr_used=False, confidence=1.0)
        assert page.number == 1
        assert page.text == "Some text"
        assert page.ocr_used is False
        assert page.confidence == 1.0

    def test_number_below_1_raises(self) -> None:
        with pytest.raises(ValidationError):
            Page(number=0, text="x", ocr_used=False, confidence=1.0)

    def test_confidence_below_0_raises(self) -> None:
        with pytest.raises(ValidationError):
            Page(number=1, text="x", ocr_used=True, confidence=-0.1)

    def test_confidence_above_1_raises(self) -> None:
        with pytest.raises(ValidationError):
            Page(number=1, text="x", ocr_used=True, confidence=1.1)

    def test_confidence_forced_to_1_when_ocr_false(self) -> None:
        page = Page(number=1, text="x", ocr_used=False, confidence=0.5)
        assert page.confidence == 1.0

    def test_confidence_preserved_when_ocr_true(self) -> None:
        page = Page(number=1, text="x", ocr_used=True, confidence=0.72)
        assert page.confidence == pytest.approx(0.72)


# ---------------------------------------------------------------------------
# Chunk
# ---------------------------------------------------------------------------


class TestChunk:
    def test_valid_construction(self) -> None:
        chunk = make_valid_chunk()
        assert chunk.doc_id == "doc-123"
        assert chunk.page == 1
        assert chunk.text == "Some chunk text."

    def test_id_auto_generated_uuid(self) -> None:
        chunk = make_valid_chunk()
        # Should look like a UUID (36 chars with hyphens)
        assert len(chunk.id) == 36
        assert chunk.id.count("-") == 4

    def test_id_not_duplicated_across_instances(self) -> None:
        a = make_valid_chunk()
        b = make_valid_chunk()
        assert a.id != b.id

    def test_id_explicit_value_preserved(self) -> None:
        chunk = make_valid_chunk(id="my-custom-id")
        assert chunk.id == "my-custom-id"

    def test_page_below_1_raises(self) -> None:
        with pytest.raises(ValidationError):
            make_valid_chunk(page=0)

    def test_text_empty_raises(self) -> None:
        with pytest.raises(ValidationError):
            make_valid_chunk(text="")

    def test_text_over_10000_chars_raises(self) -> None:
        with pytest.raises(ValidationError):
            make_valid_chunk(text="x" * 10_001)

    def test_text_exactly_10000_chars_valid(self) -> None:
        chunk = make_valid_chunk(text="x" * 10_000)
        assert len(chunk.text) == 10_000

    def test_missing_doc_id_in_metadata_raises(self) -> None:
        with pytest.raises(ValidationError):
            make_valid_chunk(metadata={"page": "1", "doc_type": "pdf"})

    def test_missing_page_in_metadata_raises(self) -> None:
        with pytest.raises(ValidationError):
            make_valid_chunk(metadata={"doc_id": "doc-123", "doc_type": "pdf"})

    def test_missing_doc_type_in_metadata_raises(self) -> None:
        with pytest.raises(ValidationError):
            make_valid_chunk(metadata={"doc_id": "doc-123", "page": "1"})

    def test_none_doc_id_in_metadata_raises(self) -> None:
        # dict[str, str] won't accept None natively in Pydantic v2, but
        # the model_validator also guards against it explicitly.
        with pytest.raises((ValidationError, TypeError)):
            make_valid_chunk(metadata={"doc_id": None, "page": "1", "doc_type": "pdf"})  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# Document
# ---------------------------------------------------------------------------


class TestDocument:
    def test_valid_construction(self) -> None:
        doc = make_valid_document()
        assert doc.filename == "report.pdf"
        assert doc.doc_type == DocType.pdf

    def test_valid_64_char_lowercase_hex_id(self) -> None:
        doc_id = make_valid_doc_id()
        doc = make_valid_document(id=doc_id)
        assert doc.id == doc_id

    def test_uppercase_hex_id_raises(self) -> None:
        uppercase_id = make_valid_doc_id().upper()
        with pytest.raises(ValidationError):
            make_valid_document(id=uppercase_id)

    def test_63_char_id_raises(self) -> None:
        short_id = "a" * 63
        with pytest.raises(ValidationError):
            make_valid_document(id=short_id)

    def test_non_hex_char_in_id_raises(self) -> None:
        bad_id = "g" * 64  # 'g' is not a hex character
        with pytest.raises(ValidationError):
            make_valid_document(id=bad_id)

    def test_filename_empty_raises(self) -> None:
        with pytest.raises(ValidationError):
            make_valid_document(filename="")

    def test_filename_over_255_chars_raises(self) -> None:
        with pytest.raises(ValidationError):
            make_valid_document(filename="a" * 256)

    def test_to_text_joins_pages_ascending_order(self) -> None:
        pages = [
            make_valid_page(number=3, text="third"),
            make_valid_page(number=1, text="first"),
            make_valid_page(number=2, text="second"),
        ]
        doc = make_valid_document(pages=pages)
        assert doc.to_text() == "first\nsecond\nthird"

    def test_to_text_single_page_no_trailing_newline(self) -> None:
        doc = make_valid_document(pages=[make_valid_page(number=1, text="only")])
        assert doc.to_text() == "only"

    def test_to_text_already_sorted_pages(self) -> None:
        pages = [
            make_valid_page(number=1, text="a"),
            make_valid_page(number=2, text="b"),
        ]
        doc = make_valid_document(pages=pages)
        assert doc.to_text() == "a\nb"


# ---------------------------------------------------------------------------
# Citation
# ---------------------------------------------------------------------------


class TestCitation:
    def test_valid_construction(self) -> None:
        cit = Citation(doc_id="doc-abc", page=5)
        assert cit.doc_id == "doc-abc"
        assert cit.page == 5

    def test_page_below_1_raises(self) -> None:
        with pytest.raises(ValidationError):
            Citation(doc_id="doc-abc", page=0)


# ---------------------------------------------------------------------------
# AnswerWithCitations
# ---------------------------------------------------------------------------


class TestAnswerWithCitations:
    def test_valid_construction_with_citations(self) -> None:
        answer = AnswerWithCitations(
            answer="The contract expires in 2026.",
            citations=[Citation(doc_id="doc-1", page=3)],
        )
        assert answer.answer == "The contract expires in 2026."
        assert len(answer.citations) == 1

    def test_valid_construction_empty_citations(self) -> None:
        answer = AnswerWithCitations(answer="Some answer.", citations=[])
        assert answer.citations == []

    def test_default_citations_is_empty_list(self) -> None:
        answer = AnswerWithCitations(answer="Some answer.")
        assert answer.citations == []

    def test_answer_empty_string_raises(self) -> None:
        with pytest.raises(ValidationError):
            AnswerWithCitations(answer="")
