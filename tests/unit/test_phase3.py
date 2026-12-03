"""Unit tests for the XLSX/CSV loaders, the academic python_check, MCP server, UI helpers
and the hook scripts."""

from __future__ import annotations

import asyncio
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest

from core.exceptions import LoaderError
from core.loaders.excel import CSVLoader, XLSXLoader
from core.packs import load_packs
from mcp_server import create_server
from ui_gradio import render_result, risk_label

ROOT = Path(__file__).resolve().parents[2]


# ----------------------------------------------------------------------------- excel / csv


def test_xlsx_one_page_per_sheet_with_stats(tmp_path: Path) -> None:
    path = tmp_path / "book.xlsx"
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        pd.DataFrame({"x": [1.234, 2.0, 3.0]}).to_excel(writer, sheet_name="First", index=False)
        pd.DataFrame({"name": []}).to_excel(writer, sheet_name="Empty", index=False)
    doc = XLSXLoader().load(path)
    assert [p.number for p in doc.pages] == [1, 2]
    assert "x: min 1.23, max 3.00, mean 2.08" in doc.pages[0].text
    assert doc.pages[1].text == "Sheet: Empty\nColumns: name"
    assert all(not p.ocr_used and p.confidence == 1.0 for p in doc.pages)


def test_csv_single_page(tmp_path: Path) -> None:
    path = tmp_path / "data.csv"
    path.write_text("a;b\n1;2\n3;4\n")
    doc = CSVLoader().load(path)
    assert len(doc.pages) == 1 and doc.pages[0].number == 1
    assert "Columns: a, b" in doc.pages[0].text


def test_corrupt_xlsx_names_file(tmp_path: Path) -> None:
    bad = tmp_path / "bad.xlsx"
    bad.write_bytes(b"nope")
    with pytest.raises(LoaderError, match="bad.xlsx"):
        XLSXLoader().load(bad)


# ----------------------------------------------------------------------------- academic check


def test_quiz_check_rejects_answer_not_in_options() -> None:
    schemas = load_packs(ROOT / "apps")["academic"].task("quiz")
    quiz = schemas.output_class.model_validate(
        {
            "questions": [
                {
                    "question": "Where is the Calvin cycle?",
                    "type": "mcq",
                    "options": ["Stroma", "Thylakoid", "Nucleus", "Wall"],
                    "correct_answer": "Cytoplasm",
                    "explanation": "x",
                    "difficulty": "easy",
                    "source_page": 2,
                }
            ]
        }
    )
    with pytest.raises(ValueError, match="not an option"):
        schemas.python_check_fn(quiz)  # type: ignore[misc]


# ----------------------------------------------------------------------------- MCP server


class StubEngine:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def ingest(self, path: Path) -> str:
        return "d" * 64

    def ask(self, doc_id: str, question: str):
        raise ValueError(f"Unknown doc_id {doc_id!r}")

    def run_task_response(self, app, task, doc_id, question):
        self.calls.append((app, task, doc_id, question))
        return {"result": {}, "question": question}


def call(server, name: str, **args):
    result = asyncio.run(server.call_tool(name, args))
    return result.structured_content


def test_mcp_lists_generic_and_pack_tools() -> None:
    tools = {t.name for t in asyncio.run(create_server(StubEngine()).list_tools())}
    assert {"ingest", "ask", "run_task", "legal_clauses", "academic_quiz"} <= tools


def test_mcp_ingest_and_errors(tmp_path: Path) -> None:
    server = create_server(StubEngine())
    file = tmp_path / "a.pdf"
    file.write_bytes(b"x")
    assert call(server, "ingest", path=str(file)) == {"doc_id": "d" * 64}
    assert "file not found" in call(server, "ingest", path=str(tmp_path / "missing.pdf"))["error"]
    assert "Unknown doc_id" in call(server, "ask", doc_id="zz", question="q")["error"]


def test_mcp_run_task_empty_question_becomes_none() -> None:
    engine = StubEngine()
    call(create_server(engine), "run_task", app="legal", task="clauses", doc_id="d")
    assert engine.calls[-1] == ("legal", "clauses", "d", None)


# ----------------------------------------------------------------------------- UI helpers


def test_risk_labels() -> None:
    assert [risk_label(v) for v in ("low", "medium", "high")] == [
        "Safe 🕯️",
        "Haunted 👻",
        "Deadly 💀",
    ]
    assert risk_label("weird") == "weird"
    assert risk_label(3) == 3


def test_render_result_shows_badge_page_and_disclaimer() -> None:
    page = render_result(
        {
            "result": {
                "clauses": [
                    {"title": "Renewal", "risk_level": "high", "source_page": 2, "text": "t"}
                ]
            },
            "disclaimer": "Not legal advice.",
        }
    )
    assert "Deadly 💀" in page and "page 2" in page and "Not legal advice." in page


# ----------------------------------------------------------------------------- hook scripts


def run_script(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, *args], cwd=ROOT, capture_output=True, text=True, timeout=120
    )


def test_validate_pack_script(tmp_path: Path) -> None:
    ok = run_script("scripts/validate_pack.py", "apps/legal/app.yaml")
    assert ok.returncode == 0 and "OK pack 'legal'" in ok.stdout
    bad = run_script("scripts/validate_pack.py", str(tmp_path / "nope" / "app.yaml"))
    assert bad.returncode == 1 and "ERROR" in bad.stdout


def test_ingest_smoke_script(tmp_path: Path) -> None:
    ok = run_script("scripts/ingest_smoke.py", "data/samples/sales_paris.csv")
    assert ok.returncode == 0 and ok.stdout.startswith("OK")
    broken = tmp_path / "broken.docx"
    broken.write_bytes(b"nope")
    fail = run_script("scripts/ingest_smoke.py", str(broken))
    assert fail.returncode == 1 and "step 'load'" in fail.stdout
