"""DocBones HTTP API.

Run with: ``uv run uvicorn api.main:app --reload``
"""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path
from typing import Any

from fastapi import BackgroundTasks, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from core.bootstrap import UPLOAD_DIR, build_engine
from core.engine import Engine
from core.exceptions import (
    DocBonesError,
    DocumentLoadError,
    LLMOutputError,
    LoaderError,
    StoreError,
    UnknownDocumentError,
    UnknownTaskError,
)
from core.models import AnswerWithCitations
from core.packs import register_routes

logger = logging.getLogger(__name__)

MAX_UPLOAD_BYTES = 50 * 1024 * 1024
ALLOWED_EXTENSIONS = {".pdf", ".docx", ".xlsx", ".csv"}
ERROR_STATUS: dict[type[Exception], int] = {
    UnknownDocumentError: 404,
    UnknownTaskError: 404,
    LLMOutputError: 502,
    DocumentLoadError: 422,
    LoaderError: 422,
    StoreError: 503,
}


class UploadResponse(BaseModel):
    """Returned when a file is accepted for ingestion."""

    doc_id: str
    status: str


class AskRequest(BaseModel):
    """A free question about one document."""

    question: str = Field(min_length=1, max_length=2000)


def create_app(engine: Engine | None = None, upload_dir: Path = UPLOAD_DIR) -> FastAPI:
    """Create the FastAPI app; every App Pack task gets its own route."""
    engine = engine or build_engine()
    app = FastAPI(
        title="DocBones",
        description="The engine is the skeleton. Your app is the costume.",
        version="0.1.0",
    )
    app.state.engine = engine
    _add_document_routes(app, engine, upload_dir)
    register_routes(engine.packs, app, engine)
    _add_error_handlers(app)
    return app


def _add_document_routes(app: FastAPI, engine: Engine, upload_dir: Path) -> None:
    """Upload, status and question routes shared by every App Pack."""

    @app.post("/documents/upload", response_model=UploadResponse, tags=["documents"])
    async def upload(background: BackgroundTasks, file: UploadFile = File(...)) -> UploadResponse:
        """Accept a PDF, DOCX, XLSX or CSV file (max 50 MB) and ingest it in the background."""
        suffix = Path(file.filename or "").suffix.lower()
        if suffix not in ALLOWED_EXTENSIONS:
            raise HTTPException(
                422, f"Unsupported file type {suffix!r}; use {sorted(ALLOWED_EXTENSIONS)}"
            )
        data = await file.read(MAX_UPLOAD_BYTES + 1)
        if len(data) > MAX_UPLOAD_BYTES:
            raise HTTPException(422, "File is larger than 50 MB")
        if not data:
            raise HTTPException(422, "File is empty")
        doc_id = hashlib.sha256(data).hexdigest()
        upload_dir.mkdir(parents=True, exist_ok=True)
        path = upload_dir / f"{doc_id[:16]}_{Path(file.filename or 'upload').name}"
        path.write_bytes(data)
        engine.mark_pending(doc_id)
        background.add_task(_ingest_quietly, engine, path, doc_id)
        return UploadResponse(doc_id=doc_id, status="processing")

    @app.get("/documents/{doc_id}", tags=["documents"])
    def get_document(doc_id: str) -> dict[str, Any]:
        """Document metadata and ingestion status (pending, ready or error)."""
        info = engine.get_document(doc_id)
        if info is None:
            raise HTTPException(404, f"Unknown doc_id {doc_id!r}")
        return info

    @app.post("/documents/{doc_id}/ask", response_model=AnswerWithCitations, tags=["documents"])
    def ask(doc_id: str, body: AskRequest) -> AnswerWithCitations:
        """Answer a question about the document, with [doc_id, page N] citations."""
        _require_ready(engine, doc_id)
        return engine.ask(doc_id, body.question)

    @app.get("/apps", tags=["documents"])
    def list_apps() -> list[dict[str, Any]]:
        """Installed App Packs ("costumes") and their tasks."""
        return [
            {"name": p.name, "display_name": p.display_name, "tasks": [t.id for t in p.tasks]}
            for p in engine.packs.values()
        ]


def _ingest_quietly(engine: Engine, path: Path, doc_id: str) -> None:
    """Background ingestion; failures are recorded in the status, not raised."""
    try:
        engine.ingest(path, doc_id=doc_id)
    except Exception:
        logger.exception("Ingestion failed for %s", path)


def _require_ready(engine: Engine, doc_id: str) -> None:
    """Raise 404 for unknown documents and 409 while ingestion is not finished."""
    status = engine.get_status(doc_id)
    if status == "unknown":
        raise HTTPException(404, f"Unknown doc_id {doc_id!r}")
    if status != "ready":
        raise HTTPException(409, f"Document {doc_id!r} is {status}")


def _add_error_handlers(app: FastAPI) -> None:
    """Map engine errors to HTTP status codes."""

    @app.exception_handler(DocBonesError)
    async def docbones_error(_: Request, exc: DocBonesError) -> JSONResponse:
        status = next((code for cls, code in ERROR_STATUS.items() if isinstance(exc, cls)), 500)
        return JSONResponse(status_code=status, content={"detail": str(exc)})

    @app.exception_handler(RuntimeError)
    async def backend_error(_: Request, exc: RuntimeError) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": f"LLM backend error: {exc}"})


_app: FastAPI | None = None


def __getattr__(name: str) -> Any:
    """Build ``app`` on first access so importing this module stays cheap (tests)."""
    global _app
    if name == "app":
        if _app is None:
            _app = create_app()
        return _app
    raise AttributeError(name)
