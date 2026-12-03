"""Pydantic v2 data models for the DocBones engine.

All engine components exchange instances of these models; raw dicts are never
used as a substitute for a typed model.
"""

from __future__ import annotations

import re
import uuid
from enum import StrEnum

from pydantic import BaseModel, Field, field_validator, model_validator


class DocType(StrEnum):
    """Enumeration of supported document formats."""

    pdf = "pdf"
    docx = "docx"
    xlsx = "xlsx"
    csv = "csv"


class Page(BaseModel):
    """One page of an ingested document.

    Attributes:
        number: 1-based page index.
        text: Raw or OCR-extracted page text (up to 1 000 000 characters).
        ocr_used: Whether pytesseract was invoked for this page.
        confidence: OCR confidence in [0.0, 1.0]; forced to 1.0 when ocr_used is False.
        metadata: Arbitrary key-value metadata attached to the page (e.g. heading_level).
    """

    number: int = Field(ge=1)
    text: str = Field(default="", max_length=1_000_000)
    ocr_used: bool
    confidence: float = Field(ge=0.0, le=1.0)
    metadata: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _force_confidence_when_no_ocr(self) -> Page:
        """Set confidence to 1.0 whenever OCR was not used."""
        if not self.ocr_used:
            self.confidence = 1.0
        return self


class Chunk(BaseModel):
    """A text segment produced by the chunker, ready for embedding.

    Attributes:
        id: UUID string assigned at creation.
        doc_id: Identifier of the parent document.
        page: 1-based page number this chunk was drawn from.
        text: Chunk content (1–10 000 characters).
        metadata: Must contain the keys ``doc_id``, ``page``, and ``doc_type``,
            each mapped to a non-None value.
    """

    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    doc_id: str
    page: int = Field(ge=1)
    text: str = Field(min_length=1, max_length=10_000)
    metadata: dict[str, str]

    _REQUIRED_METADATA_KEYS: frozenset[str] = frozenset({"doc_id", "page", "doc_type"})

    @model_validator(mode="after")
    def _validate_metadata_keys(self) -> Chunk:
        """Ensure required metadata keys are present and non-None."""
        for key in self._REQUIRED_METADATA_KEYS:
            if key not in self.metadata or self.metadata[key] is None:
                raise ValueError(
                    f"Chunk metadata is missing or has a null value for required key: '{key}'"
                )
        return self


class Document(BaseModel):
    """A fully ingested document, composed of one or more pages.

    Attributes:
        id: Lowercase SHA-256 hex digest (64 characters) of the raw file bytes.
        filename: Original file name (1–255 characters).
        doc_type: Format of the source file.
        pages: Ordered list of pages (1–10 000 items).
        metadata: Arbitrary key-value metadata attached to the document.
    """

    id: str
    filename: str = Field(min_length=1, max_length=255)
    doc_type: DocType
    pages: list[Page] = Field(min_length=1, max_length=10_000)
    metadata: dict[str, str] = Field(default_factory=dict)

    @field_validator("id", mode="before")
    @classmethod
    def _validate_sha256_hex(cls, v: object) -> object:
        """Reject any id that is not a 64-character lowercase hex string."""
        if not isinstance(v, str) or not re.fullmatch(r"[0-9a-f]{64}", v):
            raise ValueError(
                f"Document.id must be a 64-character lowercase hex string (SHA-256); got: {v!r}"
            )
        return v

    def to_text(self) -> str:
        """Return the full document text as a single string.

        Pages are sorted ascending by page number and joined with a newline
        character between them.

        Returns:
            Concatenated page texts, separated by ``\\n``.
        """
        sorted_pages = sorted(self.pages, key=lambda p: p.number)
        return "\n".join(p.text for p in sorted_pages)


class Citation(BaseModel):
    """A reference linking an answer fragment to a specific document page.

    Attributes:
        doc_id: Identifier of the cited document.
        page: 1-based page number within that document.
    """

    doc_id: str
    page: int = Field(ge=1)


class AnswerWithCitations(BaseModel):
    """An LLM answer together with the source citations that support it.

    Attributes:
        answer: Plain-text answer (1–100 000 characters).
        citations: List of citations (up to 1 000 items).
    """

    answer: str = Field(min_length=1, max_length=100_000)
    citations: list[Citation] = Field(default_factory=list, max_length=1_000)
