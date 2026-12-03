"""Gate 2 check against the real stack: upload a contract through the API, run `clauses`.

Usage: uv run python scripts/demo_gate2.py [path/to/contract.pdf]
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from fastapi.testclient import TestClient

from api.main import create_app

path = Path(sys.argv[1] if len(sys.argv) > 1 else "data/samples/sample_scanned.pdf")
client = TestClient(create_app())
start = time.time()
with path.open("rb") as fh:
    doc_id = client.post("/documents/upload", files={"file": (path.name, fh)}).json()["doc_id"]
print("document:", json.dumps(client.get(f"/documents/{doc_id}").json(), indent=1))
print(f"ingested in {time.time() - start:.0f}s")
start = time.time()
response = client.post(f"/legal/{doc_id}/clauses")
print(f"clauses: HTTP {response.status_code} in {time.time() - start:.0f}s")
print(json.dumps(response.json(), indent=1, ensure_ascii=False))
