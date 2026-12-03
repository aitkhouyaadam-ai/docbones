"""Engine: orchestrates ingestion, question answering and App Pack tasks.

The engine is domain-agnostic: everything domain-specific comes from App Packs.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel

import core.loaders  # noqa: F401  (registers every loader)
from core.exceptions import UnknownDocumentError, UnknownTaskError
from core.llm.client import LLMClient
from core.models import AnswerWithCitations, Chunk, Citation, Document
from core.packs import PackConfig, TaskConfig
from core.processing.chunker import TextChunker
from core.processing.cleaner import TextCleaner
from core.rag.retriever import Retriever
from core.registry import load_any
from core.store import VectorStore

logger = logging.getLogger(__name__)

IngestionStatus = Literal["pending", "ready", "error", "unknown"]
NOT_FOUND = "not found in document"
ASK_K = 10
_CITATION = re.compile(r"\[\s*([^\],]+?)\s*,\s*page\s+(\d+)\s*\]", re.IGNORECASE)

ASK_PROMPT = """You answer questions about a document using only the context below.
Each context passage ends with its source tag [doc_id, page N].
After every fact you state, copy the source tag of the passage it comes from, e.g. [{doc_id}, page 3].
If the answer is not in the context, reply exactly: {not_found}

## Context
{context}

## Question
{question}
"""

RETRY_SUFFIX = (
    "\n\nYour previous answer had no source tag. Answer again and end every sentence "
    "with its source tag in the form [doc_id, page N]."
)


class Engine:
    """Central orchestrator; holds injected components and no domain logic."""

    def __init__(
        self,
        store: VectorStore,
        retriever: Retriever,
        packs: dict[str, PackConfig],
        llm: LLMClient | None = None,
        cleaner: TextCleaner | None = None,
        chunker: TextChunker | None = None,
        metadata_path: Path | None = None,
    ) -> None:
        self.store = store
        self.retriever = retriever
        self.packs = packs
        self.llm = llm or LLMClient()
        self.cleaner = cleaner or TextCleaner()
        self.chunker = chunker or TextChunker()
        self._status: dict[str, IngestionStatus] = {}
        self._lock = threading.Lock()
        self._metadata_path = metadata_path
        self._documents: dict[str, dict[str, Any]] = self._load_metadata()

    # ------------------------------------------------------------------ ingestion

    def ingest(self, path: Path, doc_id: str | None = None) -> str:
        """Load, clean, chunk, embed and store a file; return its doc_id (SHA-256).

        A file whose hash is already stored is not processed again.

        Raises:
            FileNotFoundError, DocumentLoadError, LoaderError, StoreError, ValueError.
        """
        path = Path(path)
        doc_id = doc_id or hashlib.sha256(path.read_bytes()).hexdigest()
        if self.store.exists(doc_id):
            if doc_id not in self._documents:  # indexed before metadata was saved
                document = load_any(path)
                self._remember(document, len(self._chunks_for(document)))
            self._set_status(doc_id, "ready")
            return doc_id
        self._set_status(doc_id, "pending")
        try:
            document = load_any(path)
            chunks = self._chunks_for(document)
            if not chunks:
                raise ValueError(f"No text could be extracted from {path.name}")
            self.store.add(chunks)
        except Exception:
            self._set_status(doc_id, "error")
            raise
        self._remember(document, len(chunks))
        self._set_status(doc_id, "ready")
        return doc_id

    def _chunks_for(self, document: Document) -> list[Chunk]:
        """Clean every page and chunk the document."""
        cleaned = self.cleaner.clean_pages([(p.number, p.text) for p in document.pages])
        pages = [
            page.model_copy(update={"text": text})
            for page, (_, text) in zip(document.pages, cleaned, strict=True)
        ]
        return self.chunker.chunk(document.id, document.doc_type.value, pages)

    def _remember(self, document: Document, chunk_count: int) -> None:
        """Keep lightweight document metadata for the API."""
        ocr_pages = [p for p in document.pages if p.ocr_used]
        with self._lock:
            self._documents[document.id] = {
                "doc_id": document.id,
                "filename": document.filename,
                "doc_type": document.doc_type.value,
                "pages": len(document.pages),
                "ocr_pages": len(ocr_pages),
                "min_ocr_confidence": min((p.confidence for p in ocr_pages), default=None),
                "chunks": chunk_count,
            }
            self._save_metadata()

    def _load_metadata(self) -> dict[str, dict[str, Any]]:
        """Read saved document metadata so it survives restarts (store-only data does)."""
        if self._metadata_path is None or not self._metadata_path.exists():
            return {}
        try:
            return json.loads(self._metadata_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            logger.warning("Ignoring unreadable metadata file %s", self._metadata_path)
            return {}

    def _save_metadata(self) -> None:
        """Write document metadata next to the vector store (caller holds the lock)."""
        if self._metadata_path is None:
            return
        self._metadata_path.parent.mkdir(parents=True, exist_ok=True)
        self._metadata_path.write_text(json.dumps(self._documents, indent=1), encoding="utf-8")

    def _set_status(self, doc_id: str, status: IngestionStatus) -> None:
        with self._lock:
            self._status[doc_id] = status

    def mark_pending(self, doc_id: str) -> None:
        """Record that a background ingestion of doc_id has been scheduled."""
        self._set_status(doc_id, "pending")

    def get_status(self, doc_id: str) -> IngestionStatus:
        """Return the ingestion status of doc_id ("unknown" if never seen)."""
        with self._lock:
            status = self._status.get(doc_id)
        if status:
            return status
        return "ready" if self.store.exists(doc_id) else "unknown"

    def get_document(self, doc_id: str) -> dict[str, Any] | None:
        """Return document metadata and status, or None if unknown."""
        status = self.get_status(doc_id)
        if status == "unknown":
            return None
        with self._lock:
            info = dict(self._documents.get(doc_id, {"doc_id": doc_id}))
        info["status"] = status
        return info

    # ------------------------------------------------------------------ question answering

    def ask(self, doc_id: str, question: str) -> AnswerWithCitations:
        """Answer a question with page citations.

        Retries once when the answer has no citation, then returns "not found in document".

        Raises:
            ValueError: If doc_id is not stored.
        """
        self._require_doc(doc_id)
        chunks = self.retriever.retrieve(question, ASK_K, {"doc_id": doc_id})
        if not chunks:
            return AnswerWithCitations(answer=NOT_FOUND, citations=[])
        prompt = self._build_citation_prompt(doc_id, question, chunks)
        answer = self.llm.complete(prompt)
        citations = self._parse_citations(answer, doc_id)
        if not citations and NOT_FOUND not in answer.lower():
            answer = self.llm.complete(prompt + RETRY_SUFFIX)
            citations = self._parse_citations(answer, doc_id)
        if not citations:
            return AnswerWithCitations(answer=NOT_FOUND, citations=[])
        return AnswerWithCitations(answer=answer.strip(), citations=citations)

    def _build_citation_prompt(self, doc_id: str, question: str, chunks: list[Chunk]) -> str:
        """Render the question-answering prompt."""
        return ASK_PROMPT.format(
            doc_id=doc_id,
            not_found=NOT_FOUND,
            context=self._context(chunks),
            question=question,
        )

    @staticmethod
    def _parse_citations(text: str, doc_id: str) -> list[Citation]:
        """Extract unique [<id>, page N] citations from text.

        Retrieval is filtered to one document, so every citation refers to doc_id even
        when the model copies the long id imperfectly.
        """
        seen: dict[tuple[str, int], Citation] = {}
        for _, page in _CITATION.findall(text):
            key = (doc_id, int(page))
            if key[1] >= 1 and key not in seen:
                seen[key] = Citation(doc_id=key[0], page=key[1])
        return list(seen.values())

    # ------------------------------------------------------------------ App Pack tasks

    def run_task(self, app: str, task: str, doc_id: str, question: str | None = None) -> BaseModel:
        """Run an App Pack task and return its validated output model.

        Raises:
            ValueError: Unknown app, task or doc_id, invalid LLM output, or a failing
                python_check (propagated unchanged).
        """
        pack = self.packs.get(app)
        if pack is None:
            raise UnknownTaskError(f"Unknown app {app!r}; available: {sorted(self.packs)}")
        config = pack.task(task)
        self._require_doc(doc_id)
        chunks = self.retriever.retrieve(
            question or f"{pack.description} {config.id.replace('_', ' ')}",
            config.retrieval_k,
            self._task_filter(config, doc_id),
        )
        prompt = self._render(config, chunks, question)
        result = self.llm.complete_json(prompt, config.output_class)
        if config.python_check_fn is not None:
            config.python_check_fn(result)
        return result

    def run_task_response(
        self, app: str, task: str, doc_id: str, question: str | None = None
    ) -> dict[str, Any]:
        """Run a task and wrap the result with the pack's disclaimer (for API/MCP/UI)."""
        result = self.run_task(app, task, doc_id, question)
        return {
            "app": app,
            "task": task,
            "doc_id": doc_id,
            "result": result.model_dump(mode="json"),
            "disclaimer": self.packs[app].disclaimer,
        }

    @staticmethod
    def _task_filter(config: TaskConfig, doc_id: str) -> dict[str, Any]:
        """Combine the task's own filter with the doc_id filter."""
        return {**(config.retrieval_filter or {}), "doc_id": doc_id}

    def _render(self, config: TaskConfig, chunks: list[Chunk], question: str | None) -> str:
        """Fill the task prompt's {context} and {question} placeholders."""
        template = config.prompt_template
        return template.replace("{context}", self._context(chunks)).replace(
            "{question}", question or ""
        )

    @staticmethod
    def _context(chunks: list[Chunk]) -> str:
        """Join retrieved chunks in page order, each headed by its page number."""
        ordered = sorted(chunks, key=lambda c: c.page)
        return "\n\n".join(f"### Passage from page {c.page}\n{c.text}" for c in ordered)

    def _require_doc(self, doc_id: str) -> None:
        """Raise ValueError if doc_id has not been ingested."""
        if not self.store.exists(doc_id):
            raise UnknownDocumentError(f"Unknown doc_id {doc_id!r}")
