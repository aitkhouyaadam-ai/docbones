"""Unit tests for the pack loader, the engine and the HTTP API (fake store and LLM)."""

from __future__ import annotations

import hashlib
import json
import textwrap
from pathlib import Path

import fitz
import pytest
from fastapi.testclient import TestClient

from api.main import create_app
from core.engine import NOT_FOUND, Engine
from core.exceptions import UnknownDocumentError, UnknownTaskError
from core.llm.client import LLMClient
from core.packs import load_packs
from core.rag.retriever import Retriever
from tests.fakes import MemoryStore, ScriptedBackend

ROOT = Path(__file__).resolve().parents[2]
CLAUSES_JSON = json.dumps(
    {
        "clauses": [
            {
                "clause_type": "renewal",
                "title": "Automatic renewal",
                "text": "renews automatically",
                "risk_level": "high",
                "explanation": "Long opt-out window",
                "source_page": 2,
            }
        ]
    }
)


# ----------------------------------------------------------------------------- helpers


def write_pack(apps: Path, name: str = "demo", **overrides: str) -> Path:
    """Create a minimal valid pack; overrides replace whole files."""
    folder = apps / name
    (folder / "prompts").mkdir(parents=True)
    (folder / "prompts" / "extract.md").write_text("Facts:\n{context}\n{question}")
    (folder / "schemas.py").write_text(
        overrides.get(
            "schemas",
            textwrap.dedent("""
        from pydantic import BaseModel
        class Facts(BaseModel):
            facts: list[str]
            source_page: int
        def must_have_facts(result):
            if not result.facts:
                raise ValueError("no facts found")
    """),
        )
    )
    (folder / "app.yaml").write_text(
        overrides.get(
            "yaml",
            textwrap.dedent(f"""
        name: {name}
        display_name: "Demo Ghost"
        description: "Demo pack"
        tasks:
          - id: extract
            prompt: prompts/extract.md
            output: Facts
            retrieval: {{k: 5}}
            python_check: must_have_facts
    """),
        )
    )
    return folder


def make_pdf(path: Path, pages: list[str]) -> Path:
    pdf = fitz.open()
    for text in pages:
        pdf.new_page().insert_textbox(fitz.Rect(50, 50, 550, 800), text, fontsize=11)
    pdf.save(str(path))
    pdf.close()
    return path


def make_engine(*answers: str, apps: Path = ROOT / "apps") -> tuple[Engine, ScriptedBackend]:
    backend = ScriptedBackend(*answers)
    store = MemoryStore()
    engine = Engine(store, Retriever(store), load_packs(apps), llm=LLMClient(backend))
    return engine, backend


CONTRACT = [
    "1. Payment terms. Invoices are due within 15 days of issue. " * 6,
    "3. Renewal. This Agreement renews automatically for 24 months unless notice. " * 6,
]


# ----------------------------------------------------------------------------- pack loader


def test_real_packs_load() -> None:
    packs = load_packs(ROOT / "apps")
    assert packs["legal"].display_name == "The Crypt Keeper"
    assert [t.id for t in packs["legal"].tasks] == ["clauses", "missing_clauses", "ask"]


def test_valid_pack_with_python_check(tmp_path: Path) -> None:
    write_pack(tmp_path)
    task = load_packs(tmp_path)["demo"].tasks[0]
    assert task.retrieval_k == 5 and task.python_check_fn is not None


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda y: y.replace('display_name: "Demo Ghost"\n', ""), "display_name"),
        (lambda y: y.replace("name: demo", "name: other"), "does not match folder"),
        (lambda y: y.replace("prompts/extract.md", "prompts/missing.md"), "prompt file not found"),
        (lambda y: y.replace("output: Facts", "output: Nope"), "Nope"),
        (lambda y: y.replace("{k: 5}", "{k: 99}"), "retrieval.k"),
        (lambda y: y.replace("must_have_facts", "nope_fn"), "nope_fn"),
    ],
)
def test_invalid_pack_names_the_problem(tmp_path: Path, change, message: str) -> None:
    folder = write_pack(tmp_path)
    manifest = folder / "app.yaml"
    manifest.write_text(change(manifest.read_text()))
    with pytest.raises(ValueError, match=message):
        load_packs(tmp_path)


def test_no_packs_returns_empty(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    assert load_packs(tmp_path) == {}
    assert "No App Packs" in caplog.text


# ----------------------------------------------------------------------------- engine


def test_ingest_is_cached_and_tracks_status(tmp_path: Path) -> None:
    engine, _ = make_engine()
    pdf = make_pdf(tmp_path / "c.pdf", CONTRACT)
    doc_id = engine.ingest(pdf)
    assert doc_id == hashlib.sha256(pdf.read_bytes()).hexdigest()
    assert engine.get_status(doc_id) == "ready"
    count = len(engine.store.chunks)  # type: ignore[attr-defined]
    assert engine.ingest(pdf) == doc_id
    assert len(engine.store.chunks) == count  # type: ignore[attr-defined]
    assert engine.get_document(doc_id)["pages"] == 2  # type: ignore[index]


def test_ingest_error_sets_status(tmp_path: Path) -> None:
    engine, _ = make_engine()
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"not a pdf")
    with pytest.raises(Exception):
        engine.ingest(bad)
    assert engine.get_status(hashlib.sha256(b"not a pdf").hexdigest()) == "error"


def test_ask_parses_citations(tmp_path: Path) -> None:
    engine, backend = make_engine("It renews for 24 months [abc, page 2].")
    doc_id = engine.ingest(make_pdf(tmp_path / "c.pdf", CONTRACT))
    answer = engine.ask(doc_id, "How long is the renewal?")
    assert [(c.doc_id, c.page) for c in answer.citations] == [(doc_id, 2)]
    assert f"[{doc_id}, page 2]" in backend.prompts[0]


def test_ask_without_citation_retries_then_not_found(tmp_path: Path) -> None:
    engine, backend = make_engine("No tag here.", "Still no tag.")
    doc_id = engine.ingest(make_pdf(tmp_path / "c.pdf", CONTRACT))
    answer = engine.ask(doc_id, "Renewal?")
    assert answer.answer == NOT_FOUND and answer.citations == []
    assert len(backend.prompts) == 2


def test_unknown_doc_app_and_task(tmp_path: Path) -> None:
    engine, _ = make_engine()
    with pytest.raises(UnknownDocumentError):
        engine.ask("f" * 64, "q")
    doc_id = engine.ingest(make_pdf(tmp_path / "c.pdf", CONTRACT))
    with pytest.raises(UnknownTaskError):
        engine.run_task("nope", "clauses", doc_id)
    with pytest.raises(UnknownTaskError):
        engine.run_task("legal", "nope", doc_id)


def test_run_task_returns_schema_and_filters_by_doc(tmp_path: Path) -> None:
    engine, backend = make_engine(CLAUSES_JSON)
    other = engine.ingest(make_pdf(tmp_path / "other.pdf", ["Unrelated lecture notes. " * 20]))
    doc_id = engine.ingest(make_pdf(tmp_path / "c.pdf", CONTRACT))
    response = engine.run_task_response("legal", "clauses", doc_id)
    assert response["result"]["clauses"][0]["source_page"] == 2
    assert response["disclaimer"] == "Informational only. Not legal advice."
    assert other not in backend.prompts[0] and doc_id in backend.prompts[0]


def test_python_check_error_propagates(tmp_path: Path) -> None:
    write_pack(tmp_path / "apps")
    engine, _ = make_engine('{"facts": [], "source_page": 1}', apps=tmp_path / "apps")
    doc_id = engine.ingest(make_pdf(tmp_path / "c.pdf", CONTRACT))
    with pytest.raises(ValueError, match="no facts found"):
        engine.run_task("demo", "extract", doc_id)


# ----------------------------------------------------------------------------- API


@pytest.fixture
def api(tmp_path: Path) -> tuple[TestClient, ScriptedBackend]:
    engine, backend = make_engine(CLAUSES_JSON, "Renews for 24 months [x, page 2].")
    return TestClient(create_app(engine, upload_dir=tmp_path / "uploads")), backend


def upload(client: TestClient, path: Path) -> dict:
    with path.open("rb") as fh:
        return client.post("/documents/upload", files={"file": (path.name, fh)}).json()


def test_api_full_flow(api, tmp_path: Path) -> None:
    client, _ = api
    body = upload(client, make_pdf(tmp_path / "c.pdf", CONTRACT))
    assert body["status"] == "processing"
    doc = client.get(f"/documents/{body['doc_id']}").json()
    assert doc["status"] == "ready" and doc["pages"] == 2
    clauses = client.post(f"/legal/{body['doc_id']}/clauses").json()
    assert clauses["result"]["clauses"][0]["source_page"] == 2
    answer = client.post(f"/documents/{body['doc_id']}/ask", json={"question": "Renewal?"}).json()
    assert answer["citations"][0]["page"] == 2


def test_api_rejects_bad_uploads(api, tmp_path: Path) -> None:
    client, _ = api
    txt = tmp_path / "notes.txt"
    txt.write_text("hello")
    with txt.open("rb") as fh:
        assert (
            client.post("/documents/upload", files={"file": ("notes.txt", fh)}).status_code == 422
        )
    big = b"0" * (50 * 1024 * 1024 + 1)
    response = client.post("/documents/upload", files={"file": ("big.pdf", big)})
    assert response.status_code == 422


def test_api_unknown_and_pending(api) -> None:
    client, _ = api
    assert client.get(f"/documents/{'f' * 64}").status_code == 404
    assert client.post(f"/legal/{'f' * 64}/clauses").status_code == 404
    engine: Engine = client.app.state.engine  # type: ignore[attr-defined]
    engine.mark_pending("e" * 64)
    assert client.post(f"/documents/{'e' * 64}/ask", json={"question": "q"}).status_code == 409


def test_api_lists_apps(api) -> None:
    client, _ = api
    assert {
        "name": "legal",
        "display_name": "The Crypt Keeper",
        "tasks": ["clauses", "missing_clauses", "ask"],
    } in client.get("/apps").json()


def test_metadata_survives_restart(tmp_path: Path) -> None:
    store = MemoryStore()
    meta = tmp_path / "documents.json"
    first = Engine(
        store, Retriever(store), {}, llm=LLMClient(ScriptedBackend()), metadata_path=meta
    )
    doc_id = first.ingest(make_pdf(tmp_path / "c.pdf", CONTRACT))
    second = Engine(
        store, Retriever(store), {}, llm=LLMClient(ScriptedBackend()), metadata_path=meta
    )
    assert second.get_document(doc_id)["pages"] == 2  # type: ignore[index]


def test_cached_document_without_metadata_is_described(tmp_path: Path) -> None:
    engine, _ = make_engine()
    pdf = make_pdf(tmp_path / "c.pdf", CONTRACT)
    doc_id = engine.ingest(pdf)
    engine._documents.clear()  # simulate a store filled by an older version
    engine.ingest(pdf)
    assert engine.get_document(doc_id)["chunks"] >= 1  # type: ignore[index]
