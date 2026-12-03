"""Unit tests for the cleaner and the chunker."""

from __future__ import annotations

import re
import uuid

from core.models import Page
from core.processing.chunker import TextChunker
from core.processing.cleaner import TextCleaner

DOC_ID = "a" * 64


def page(number: int, text: str) -> Page:
    return Page(number=number, text=text, ocr_used=False, confidence=1.0)


# ----------------------------------------------------------------------------- cleaner


def test_header_stripped_on_three_consecutive_pages() -> None:
    pages = [(n, f"ACME CONFIDENTIAL\nBody of page {n}\nPage footer") for n in (1, 2, 3)]
    cleaned = TextCleaner().clean_pages(pages)
    assert all("ACME CONFIDENTIAL" not in text for _, text in cleaned)
    assert all("Page footer" not in text for _, text in cleaned)
    assert cleaned[1][1] == "Body of page 2"


def test_header_kept_on_only_two_pages() -> None:
    pages = [(1, "HEADER\nOne"), (2, "HEADER\nTwo"), (3, "Other\nThree")]
    cleaned = TextCleaner().clean_pages(pages)
    assert cleaned[0][1].startswith("HEADER")


def test_soft_hyphen_joined() -> None:
    assert TextCleaner().clean("photo­\nsynthesis") == "photosynthesis"


def test_hard_hyphen_joined_unless_compound() -> None:
    assert TextCleaner().clean("termi-\nnation") == "termination"
    cleaner = TextCleaner(compound_words={"well-known"})
    assert cleaner.clean("well-\nknown") == "well-known"


def test_whitespace_and_paragraphs() -> None:
    text = "a  b\t c\r\n\n\n\nnext"
    assert TextCleaner().clean(text) == "a b c\n\nnext"


def test_empty_input() -> None:
    assert TextCleaner().clean("  \n ") == ""


# ----------------------------------------------------------------------------- chunker


def test_empty_pages_give_no_chunks() -> None:
    assert TextChunker().chunk(DOC_ID, "pdf", [page(1, "   ")]) == []


def test_long_page_is_split_with_overlap() -> None:
    words = [f"w{i}" for i in range(1000)]
    chunks = TextChunker().chunk(DOC_ID, "pdf", [page(1, " ".join(words))])
    assert len(chunks) == 2
    first, second = chunks[0].text.split(), chunks[1].text.split()
    assert len(first) == 600
    assert first[-100:] == second[:100]
    assert all(1 <= len(c.text.split()) <= 600 for c in chunks)


def test_atx_and_setext_headings_start_new_chunks() -> None:
    text = "intro words here\n# Termination\nclause text\nPayment\n=======\nfees"
    chunks = TextChunker().chunk(DOC_ID, "pdf", [page(1, text)])
    assert [c.text.split()[0] for c in chunks] == ["intro", "#", "Payment"]


def test_chunks_carry_provenance_and_uuid() -> None:
    chunks = TextChunker().chunk(DOC_ID, "docx", [page(2, "alpha"), page(5, "beta")])
    assert [c.page for c in chunks] == [2, 5]
    for chunk in chunks:
        assert chunk.metadata == {"doc_id": DOC_ID, "page": str(chunk.page), "doc_type": "docx"}
        uuid.UUID(chunk.id)
        assert not re.search(r"\s{2,}", chunk.text)
