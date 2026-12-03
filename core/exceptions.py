"""Exception hierarchy for the DocBones engine."""

from __future__ import annotations


class DocBonesError(Exception):
    """Base class for all DocBones engine errors."""


class DocumentLoadError(DocBonesError):
    """PDF file corrupt or OCR failure."""


class LoaderError(DocBonesError):
    """DOCX, XLSX, or CSV parse failure."""


class StoreError(DocBonesError):
    """Chroma collection unavailable."""


class UnknownDocumentError(DocBonesError, ValueError):
    """The doc_id has not been ingested."""


class UnknownTaskError(DocBonesError, ValueError):
    """The App Pack or task name does not exist."""


class LLMOutputError(DocBonesError, ValueError):
    """The LLM returned output that failed schema validation twice."""
