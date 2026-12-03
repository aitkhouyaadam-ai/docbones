"""Serverless wiring of the engine (Vercel): hosted embeddings, Blob store, LLM via a gateway.

Same Engine, same App Packs, same prompts and schemas; only the heavy local components are
swapped for hosted ones, because a Vercel Function has no GPU, no Tesseract binary, no
persistent disk and a 500 MB size limit.
"""

from __future__ import annotations

import hashlib
import os
from functools import lru_cache
from pathlib import Path
from typing import Any

from core.engine import Engine
from core.gateway_auth import GATEWAY_URL, gateway_key
from core.llm.client import LLMClient, OpenAICompatibleBackend
from core.models import Document
from core.packs import load_packs
from core.processing.gateway_embedder import GatewayEmbedder
from core.rag.retriever import Retriever
from core.store.blob_store import BlobStore

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_LLM = "google/gemini-2.5-flash"


class CloudEngine(Engine):
    """Engine whose document metadata lives in the shared store, not on a local disk."""

    store: BlobStore

    def ingest(self, path: Path, doc_id: str | None = None) -> str:
        """Skip the whole pipeline (OCR included) when the store already has the document."""
        path = Path(path)
        doc_id = doc_id or hashlib.sha256(path.read_bytes()).hexdigest()
        meta = self.store.load_meta(doc_id) if self.store.exists(doc_id) else None
        if meta:
            with self._lock:
                self._documents[doc_id] = meta
            self._set_status(doc_id, "ready")
            return doc_id
        return super().ingest(path, doc_id)

    def _remember(self, document: Document, chunk_count: int) -> None:
        super()._remember(document, chunk_count)
        with self._lock:
            info = dict(self._documents[document.id])
        engine = document.metadata.get("ocr_engine")
        if engine:
            info["ocr_engine"] = engine
            if engine == "vision":
                info["min_ocr_confidence"] = None  # a vision model reports no confidence
        with self._lock:
            self._documents[document.id] = info
        self.store.save_meta(document.id, info)

    def get_document(self, doc_id: str) -> dict[str, Any] | None:
        with self._lock:
            known = doc_id in self._documents
        if not known:
            meta = self.store.load_meta(doc_id)
            if meta:
                with self._lock:
                    self._documents[doc_id] = meta
        return super().get_document(doc_id)


class GatewayBackend(OpenAICompatibleBackend):
    """OpenAI-compatible backend on Vercel AI Gateway, authenticated per request (OIDC).

    Model from ``GATEWAY_MODEL`` (default: Gemini 2.5 Flash).
    """

    name = "gateway"

    def __init__(self) -> None:  # no key check at start-up: the OIDC token comes per request
        self.base_url = GATEWAY_URL
        self.model_id = os.environ.get("GATEWAY_MODEL", DEFAULT_LLM)
        self.timeout = float(os.environ.get("LLM_TIMEOUT_S", "240"))

    @property
    def api_key(self) -> str:  # type: ignore[override]
        key = gateway_key()
        if not key:
            raise RuntimeError("gateway: no AI Gateway credential (set AI_GATEWAY_API_KEY)")
        return key

    @api_key.setter
    def api_key(self, value: str) -> None:  # the parent __init__ is not used
        pass


def _llm() -> LLMClient:
    """Vercel AI Gateway unless LLM_BACKEND explicitly picks another backend."""
    if os.environ.get("LLM_BACKEND"):
        return LLMClient()
    return LLMClient(GatewayBackend())


GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/openai"


def configure_gemini() -> None:
    """With GEMINI_API_KEY (free key from Google AI Studio), use Gemini's OpenAI-compatible API
    for the LLM, the OCR and the embeddings instead of Vercel AI Gateway."""
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        return
    model = os.environ.get("GEMINI_MODEL", "gemini-flash-latest")
    for name, value in {
        "LLM_BACKEND": "openai",
        "OPENAI_BASE_URL": GEMINI_URL,
        "OPENAI_API_KEY": key,
        "OPENAI_MODEL": model,
        "OPENAI_FALLBACK_MODEL": "gemini-flash-lite-latest",
        "LLM_TIMEOUT_S": "240",
        "OCR_BACKEND": "vision",
        "OCR_BASE_URL": GEMINI_URL,
        "OCR_API_KEY": key,
        "OCR_MODEL": model,
        "OCR_FALLBACK_MODEL": "gemini-flash-lite-latest",
        "EMBEDDINGS_BASE_URL": GEMINI_URL,
        "EMBEDDINGS_API_KEY": key,
        "EMBEDDINGS_MODEL": "gemini-embedding-001",
    }.items():
        os.environ.setdefault(name, value)


@lru_cache(maxsize=1)
def build_cloud_engine() -> CloudEngine:
    """Create the process-wide serverless Engine."""
    try:
        from dotenv import load_dotenv

        load_dotenv(ROOT / ".env")
    except ImportError:
        pass
    configure_gemini()
    store = BlobStore(GatewayEmbedder())
    return CloudEngine(
        store=store,
        retriever=Retriever(store),
        packs=load_packs(ROOT / "apps"),
        llm=_llm(),
        metadata_path=None,
    )
