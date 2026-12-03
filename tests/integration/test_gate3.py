"""Gate 3: every task of both costumes works through the API, MCP and the Gradio adapter,
and every response matches the task's declared output schema.

The LLM is scripted (valid JSON per task) so the gate checks the wiring, not model quality;
`scripts/demo_gate2.py` and `scripts/demo_all_tasks.py` run the same flows on a real LLM.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api.main import create_app
from core.engine import Engine
from core.llm.client import LLMClient
from core.packs import load_packs
from core.rag.retriever import Retriever
from mcp_server import create_server
from tests.fakes import MemoryStore
from ui_gradio import run_task as ui_run_task

ROOT = Path(__file__).resolve().parents[2]
SAMPLES = ROOT / "data" / "samples"

ANSWERS = {
    "clauses": {
        "clauses": [
            {
                "clause_type": "renewal",
                "title": "Renewal",
                "text": "renews",
                "risk_level": "high",
                "explanation": "x",
                "source_page": 2,
            }
        ]
    },
    "missing_clauses": {
        "missing_clauses": [{"clause_type": "indemnity", "why_it_matters": "x"}],
        "pages_reviewed": [1, 2, 3],
    },
    "ask": {"answer": "24 months", "source_page": 2},
    "summary": {
        "title": "Photosynthesis",
        "one_liner": "x",
        "abstract": "y",
        "key_points": [{"point": "Calvin cycle in stroma", "source_page": 2}],
        "source_page": 1,
    },
    "quiz": {
        "questions": [
            {
                "question": "Q?",
                "type": "true_false",
                "options": ["True", "False"],
                "correct_answer": "True",
                "explanation": "e",
                "difficulty": "easy",
                "source_page": 1,
            }
        ]
    },
    "quiz_check": {
        "results": [{"question": "Q?", "is_correct": True, "explanation": "e", "source_page": 1}]
    },
}
CASES = [
    ("legal", "clauses"),
    ("legal", "missing_clauses"),
    ("legal", "ask"),
    ("academic", "summary"),
    ("academic", "quiz"),
    ("academic", "quiz_check"),
]
DOCS = {"legal": SAMPLES / "contract.pdf", "academic": SAMPLES / "lecture_photosynthesis.docx"}


class TaskAwareBackend:
    """Answers with the canned JSON of whichever task the prompt belongs to."""

    name = "gate3"
    structured_output = True

    def complete(self, prompt: str, json_schema=None) -> str:
        titles = {
            "# Clause detection": "clauses",
            "# Missing clauses": "missing_clauses",
            "# Contract question": "ask",
            "# Course summary": "summary",
            "# Quiz generation": "quiz",
            "# Quiz verification": "quiz_check",
        }
        task = next(t for title, t in titles.items() if prompt.startswith(title))
        return json.dumps(ANSWERS[task])


@pytest.fixture(scope="module")
def setup() -> tuple[Engine, dict[str, str]]:
    store = MemoryStore()
    engine = Engine(
        store, Retriever(store), load_packs(ROOT / "apps"), llm=LLMClient(TaskAwareBackend())
    )
    return engine, {app: engine.ingest(path) for app, path in DOCS.items()}


def check(interface: str, app: str, task: str, payload: dict, engine: Engine) -> None:
    schema = engine.packs[app].task(task).output_class
    try:
        schema.model_validate(payload["result"])
    except Exception as exc:  # pragma: no cover - message only
        pytest.fail(f"{interface} / {app}.{task}: schema mismatch: {exc}")


@pytest.mark.parametrize(("app", "task"), CASES)
def test_api(setup, app: str, task: str) -> None:
    engine, docs = setup
    response = TestClient(create_app(engine)).post(
        f"/{app}/{docs[app]}/{task}", json={"question": "q"}
    )
    assert response.status_code == 200, response.text
    check("api", app, task, response.json(), engine)


@pytest.mark.parametrize(("app", "task"), CASES)
def test_mcp(setup, app: str, task: str) -> None:
    engine, docs = setup
    server = create_server(engine)
    result = asyncio.run(server.call_tool(f"{app}_{task}", {"doc_id": docs[app], "question": "q"}))
    check("mcp", app, task, result.structured_content, engine)


@pytest.mark.parametrize(("app", "task"), CASES)
def test_gradio(setup, app: str, task: str) -> None:
    engine, docs = setup
    pack = engine.packs[app]
    html, payload = ui_run_task(engine, pack, pack.task(task), docs[app], "q")
    assert payload is not None, html
    check("gradio", app, task, payload, engine)
