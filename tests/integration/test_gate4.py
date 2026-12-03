"""Gate 4: every sample format ingests into retrievable chunks, every costume task returns
schema-valid JSON through the API with at least one page reference, and the delivery files
exist."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from api.main import create_app
from core.engine import Engine
from core.llm.client import LLMClient
from core.packs import load_packs
from core.rag.retriever import Retriever
from tests.fakes import MemoryStore
from tests.integration.test_gate3 import CASES, DOCS, TaskAwareBackend

ROOT = Path(__file__).resolve().parents[2]
SAMPLES = ROOT / "data" / "samples"
FORMATS = ["contract.pdf", "lecture_photosynthesis.docx", "sales.xlsx", "sales_paris.csv"]


def page_numbers(value: Any) -> list[int]:
    """Every page reference found in a result (source_page fields and pages_reviewed lists)."""
    if isinstance(value, dict):
        found = [v for k, v in value.items() if k == "source_page" and isinstance(v, int)]
        found += [p for p in value.get("pages_reviewed", []) if isinstance(p, int)]
        return found + [p for v in value.values() for p in page_numbers(v)]
    if isinstance(value, list):
        return [p for item in value for p in page_numbers(item)]
    return []


@pytest.fixture(scope="module")
def engine() -> Engine:
    store = MemoryStore()
    return Engine(
        store, Retriever(store), load_packs(ROOT / "apps"), llm=LLMClient(TaskAwareBackend())
    )


@pytest.mark.parametrize("name", FORMATS)
def test_each_format_is_retrievable(engine: Engine, name: str) -> None:
    doc_id = engine.ingest(SAMPLES / name)
    assert engine.retriever.retrieve("summary", k=3, filter={"doc_id": doc_id})


@pytest.mark.parametrize(("app", "task"), CASES)
def test_every_task_has_page_reference(engine: Engine, app: str, task: str) -> None:
    doc_id = engine.ingest(DOCS[app])
    response = TestClient(create_app(engine)).post(
        f"/{app}/{doc_id}/{task}", json={"question": "q"}
    )
    assert response.status_code == 200, response.text
    engine.packs[app].task(task).output_class.model_validate(response.json()["result"])
    assert any(p > 0 for p in page_numbers(response.json()["result"]))


def test_delivery_files_exist() -> None:
    for name in ["README.md", "LICENSE", ".env.example", ".kiro/steering/app-pack-conventions.md"]:
        assert (ROOT / name).is_file(), name
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "Install in 3 commands" in readme and "Build your own costume in 5 steps" in readme
    assert ".env" in (ROOT / ".gitignore").read_text()
