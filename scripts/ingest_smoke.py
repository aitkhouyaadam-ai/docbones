"""Ingestion smoke test for one sample file: load -> clean -> chunk (no LLM, no vector DB).

Usage:
    uv run python scripts/ingest_smoke.py data/samples/<file>

Exit code 0 on success, 1 on failure (the failing step is printed). Used by the Kiro hook
that runs when a file is added to data/samples/.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import core.loaders  # noqa: E402,F401
from core.processing.chunker import TextChunker  # noqa: E402
from core.processing.cleaner import TextCleaner  # noqa: E402
from core.registry import load_any  # noqa: E402


def main(argv: list[str]) -> int:
    """Run the ingestion steps on one file and report each result."""
    if not argv:
        print("usage: ingest_smoke.py <file>")
        return 1
    path = Path(argv[0])
    start = time.time()
    step = "load"
    try:
        document = load_any(path)
        step = "clean"
        cleaned = TextCleaner().clean_pages([(p.number, p.text) for p in document.pages])
        step = "chunk"
        pages = [p.model_copy(update={"text": t}) for p, (_, t) in zip(document.pages, cleaned)]
        chunks = TextChunker().chunk(document.id, document.doc_type.value, pages)
    except Exception as exc:
        print(f"FAIL {path} at step '{step}': {exc}")
        return 1
    if not chunks:
        print(f"FAIL {path} at step 'chunk': no text extracted")
        return 1
    ocr = [p for p in document.pages if p.ocr_used]
    detail = (
        f", OCR on {len(ocr)} page(s), min confidence {min(p.confidence for p in ocr):.2f}"
        if ocr
        else ""
    )
    print(
        f"OK {path.name}: {len(document.pages)} page(s), {len(chunks)} chunk(s){detail} in {time.time() - start:.1f}s"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
