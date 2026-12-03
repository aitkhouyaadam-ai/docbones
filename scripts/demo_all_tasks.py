"""Run every task of every App Pack on the sample documents with the configured LLM.

Usage: uv run python scripts/demo_all_tasks.py [app ...]
Prints the time and the JSON result of each task. Slow on CPU-only Ollama (minutes per task).
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.bootstrap import build_engine  # noqa: E402

SAMPLES = ROOT / "data" / "samples"
DOCS = {
    "legal": (
        SAMPLES / "sample_scanned.pdf",
        {"ask": "How much notice must the Client give to stop the renewal?"},
    ),
    "academic": (SAMPLES / "lecture_photosynthesis.pdf", {"quiz": "3 questions, easy"}),
    "invoice": (SAMPLES / "invoice.pdf", {"ask": "When is the invoice due?"}),
}


def main(apps: list[str]) -> None:
    """Ingest each app's sample and run all of its tasks."""
    engine = build_engine()
    for app in apps or [a for a in DOCS if a in engine.packs]:
        path, questions = DOCS[app]
        doc_id = engine.ingest(path)
        last_result = ""
        for task in engine.packs[app].tasks:
            question = questions.get(task.id) or (
                last_result if task.id.endswith("_check") else None
            )
            start = time.time()
            try:
                response = engine.run_task_response(app, task.id, doc_id, question)
            except Exception as exc:
                print(f"\n=== {app}.{task.id}: FAILED after {time.time() - start:.0f}s: {exc}")
                continue
            last_result = json.dumps(response["result"])
            print(f"\n=== {app}.{task.id} ({time.time() - start:.0f}s)")
            print(json.dumps(response["result"], indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main(sys.argv[1:])
