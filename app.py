"""DocBones on Vercel: one FastAPI app serving the Halloween web UI and the HTTP API.

The engine, App Packs, prompts and schemas are the same as the local version; see
core/cloud.py for the hosted components. Run locally with ``uvicorn app:app``.
"""

from __future__ import annotations

import hashlib
import json
import tempfile
import time
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, Response
from pydantic import BaseModel, Field

from core.cloud import build_cloud_engine
from core.exceptions import (
    DocBonesError,
    DocumentLoadError,
    LLMOutputError,
    LoaderError,
    StoreError,
    UnknownDocumentError,
    UnknownTaskError,
)
from core.gateway_auth import remember_request_token
from core.packs import register_routes
from web import render

# Same contract as api/main.py (which imports the local Chroma stack, so it is not reused here).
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
    """Returned when a file has been ingested."""

    doc_id: str
    status: str


class AskRequest(BaseModel):
    """A free question about one document."""

    question: str = Field(min_length=1, max_length=2000)


def _add_error_handlers(app: FastAPI) -> None:
    """Map engine errors to HTTP status codes."""

    @app.exception_handler(DocBonesError)
    async def docbones_error(_: Request, exc: DocBonesError) -> JSONResponse:
        status = next((code for cls, code in ERROR_STATUS.items() if isinstance(exc, cls)), 500)
        return JSONResponse(status_code=status, content={"detail": str(exc)})

    @app.exception_handler(RuntimeError)
    async def backend_error(_: Request, exc: RuntimeError) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": f"LLM backend error: {exc}"})

STATIC = Path(__file__).resolve().parent / "web" / "static"
UPLOAD_DIR = Path(tempfile.gettempdir()) / "docbones-uploads"
# Vercel Functions accept request bodies up to 4.5 MB.
MAX_UPLOAD_BYTES = 4 * 1024 * 1024

engine = build_cloud_engine()
app = FastAPI(
    title="DocBones",
    description="The engine is the skeleton. Your app is the costume. (Vercel edition)",
    version="0.1.0",
)
app.state.engine = engine


@app.middleware("http")
async def oidc_token(request: Request, call_next: Any) -> Any:
    """Vercel signs each request with an OIDC token that AI Gateway accepts as a key."""
    remember_request_token(request.headers.get("x-vercel-oidc-token"))
    return await call_next(request)


class TaskRequest(BaseModel):
    """A costume task run from the web UI."""

    app: str
    task: str
    doc_id: str = Field(min_length=1)
    question: str | None = None


class UiAskRequest(BaseModel):
    """A free question from the web UI."""

    doc_id: str = Field(min_length=1)
    question: str = Field(min_length=1, max_length=2000)


# ----------------------------------------------------------------------------- helpers


def _save_upload(filename: str, data: bytes) -> tuple[str, Path]:
    """Validate an uploaded file and write it to /tmp; return (doc_id, path)."""
    suffix = Path(filename or "").suffix.lower()
    if suffix not in ALLOWED_EXTENSIONS:
        raise HTTPException(422, f"Unsupported file type {suffix!r}; use PDF, DOCX, XLSX or CSV")
    if not data:
        raise HTTPException(422, "File is empty")
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "File is larger than 4 MB (the limit of the online demo)")
    doc_id = hashlib.sha256(data).hexdigest()
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    path = UPLOAD_DIR / f"{doc_id[:16]}_{Path(filename).name}"
    path.write_bytes(data)
    return doc_id, path


def _ingest_card(path: Path) -> dict[str, Any]:
    """Ingest a file and return its doc_id and X-ray card."""
    try:
        doc_id = engine.ingest(path)
    except Exception as exc:
        return {"doc_id": "", "html": render.error_card(f"Could not read {path.name}", str(exc))}
    info = engine.get_document(doc_id) or {"doc_id": doc_id}
    return {"doc_id": doc_id, "html": render.document_card(path, info)}


# ----------------------------------------------------------------------------- web UI


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def index() -> str:
    page = (STATIC / "index.html").read_text(encoding="utf-8")
    return page.replace("<!--HEADER-->", render._header()).replace(
        "<!--EMPTY_DOC-->", render.EMPTY_DOC
    )


@app.get("/static/style.css", include_in_schema=False)
def style() -> Response:
    css = render.CSS + (STATIC / "web.css").read_text(encoding="utf-8")
    return Response(css, media_type="text/css", headers={"Cache-Control": "public, max-age=300"})


@app.get("/static/app.js", include_in_schema=False)
def script() -> Response:
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    return Response(
        js, media_type="text/javascript", headers={"Cache-Control": "public, max-age=300"}
    )


@app.get("/api/ui/config", tags=["web UI"])
def ui_config() -> dict[str, Any]:
    """Costumes, their colours and tasks, and the sample files."""
    packs = [
        {
            "name": p.name,
            "display_name": p.display_name,
            "description": p.description,
            "color": render.costume_color(p.name, i),
            "tasks": [t.id for t in p.tasks],
        }
        for i, p in enumerate(engine.packs.values())
    ]
    samples = [
        {"key": f, "label": label}
        for label, f in render.SAMPLES.items()
        if (render.SAMPLES_DIR / f).exists()
    ]
    return {"packs": packs, "samples": samples}


@app.post("/api/ui/sample/{filename}", tags=["web UI"])
def ui_sample(filename: str) -> dict[str, Any]:
    """Ingest one of the bundled sample files."""
    if filename not in render.SAMPLES.values():
        raise HTTPException(404, "Unknown sample")
    return _ingest_card(render.SAMPLES_DIR / filename)


@app.post("/api/ui/upload", tags=["web UI"])
async def ui_upload(file: UploadFile = File(...)) -> dict[str, Any]:
    """Ingest an uploaded file (PDF, DOCX, XLSX or CSV, up to 4 MB online)."""
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    _, path = _save_upload(file.filename or "upload", data)
    return _ingest_card(path)


@app.post("/api/ui/task", tags=["web UI"])
def ui_task(body: TaskRequest) -> dict[str, Any]:
    """Run a costume task and return the rendered cards plus the raw JSON."""
    pack = engine.packs.get(body.app)
    if pack is None:
        raise HTTPException(404, f"Unknown costume {body.app!r}")
    start = time.time()
    try:
        response = engine.run_task_response(
            body.app, body.task, body.doc_id.strip(), (body.question or "").strip() or None
        )
    except Exception as exc:
        title = f"{body.task.replace('_', ' ').capitalize()} failed"
        return {"html": render.error_card(title, str(exc)), "raw": None}
    return {"html": render.render_result(response, time.time() - start), "raw": response}


@app.post("/api/ui/ask", tags=["web UI"])
def ui_ask(body: UiAskRequest) -> dict[str, Any]:
    """Answer a free question with page citations."""
    try:
        answer = engine.ask(body.doc_id.strip(), body.question)
    except Exception as exc:
        return {"html": render.error_card("Could not answer", str(exc))}
    pages = sorted({c.page for c in answer.citations})
    chips = "".join(f"<span class='db-page'>page {p}</span>" for p in pages)
    return {
        "html": f"<div class='db-result'><p>{render._esc(answer.answer)}</p>"
        f"<div class='db-cites'>{chips}</div></div>"
    }


# ----------------------------------------------------------------------------- HTTP API


@app.post("/documents/upload", response_model=UploadResponse, tags=["documents"])
async def upload(file: UploadFile = File(...)) -> UploadResponse:
    """Accept a PDF, DOCX, XLSX or CSV file and ingest it (synchronously on Vercel)."""
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    doc_id, path = _save_upload(file.filename or "upload", data)
    engine.ingest(path, doc_id=doc_id)
    return UploadResponse(doc_id=doc_id, status=engine.get_status(doc_id))


@app.get("/documents/{doc_id}", tags=["documents"])
def get_document(doc_id: str) -> dict[str, Any]:
    """Document metadata and ingestion status."""
    info = engine.get_document(doc_id)
    if info is None:
        raise HTTPException(404, f"Unknown doc_id {doc_id!r}")
    return info


@app.post("/documents/{doc_id}/ask", tags=["documents"])
def ask(doc_id: str, body: AskRequest) -> dict[str, Any]:
    """Answer a question about the document, with [doc_id, page N] citations."""
    if engine.get_document(doc_id) is None:
        raise HTTPException(404, f"Unknown doc_id {doc_id!r}")
    return json.loads(engine.ask(doc_id, body.question).model_dump_json())


@app.get("/apps", tags=["documents"])
def list_apps() -> list[dict[str, Any]]:
    """Installed App Packs ("costumes") and their tasks."""
    return [
        {"name": p.name, "display_name": p.display_name, "tasks": [t.id for t in p.tasks]}
        for p in engine.packs.values()
    ]


register_routes(engine.packs, app, engine)
_add_error_handlers(app)
