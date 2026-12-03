"""VectorStore kept as one JSON object per document, in Vercel Blob (or a local folder).

Vercel Functions have no persistent disk and run on several instances, so the index must
live outside the function. A document is small (tens of chunks), so the store loads that
document's JSON and ranks its chunks by cosine similarity in memory.

Storage: Vercel Blob when ``BLOB_READ_WRITE_TOKEN`` is set, else ``BLOB_LOCAL_DIR``
(default ``.blobstore``) for local runs and tests.
"""

from __future__ import annotations

import json
import math
import os
import threading
from pathlib import Path
from typing import Any

from core.exceptions import StoreError
from core.models import Chunk
from core.store import VectorStore

PREFIX = "docbones/index"
MAX_K = 200


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return dot / norm if norm else 0.0


class _BlobBackend:
    """Private Vercel Blob objects."""

    def __init__(self) -> None:
        from vercel.blob import sync

        self._blob = sync

    def read(self, name: str) -> bytes | None:
        try:
            return self._blob.get_blob(name, access="private").body
        except self._blob.BlobNotFoundError:
            return None

    def write(self, name: str, data: bytes) -> None:
        self._blob.put_blob(
            name,
            data,
            access="private",
            content_type="application/json",
            allow_overwrite=True,
        )

    def delete(self, name: str) -> None:
        self._blob.delete_blob(name)


class _FolderBackend:
    """Local folder with the same behaviour (for development and tests)."""

    def __init__(self, root: Path) -> None:
        self._root = root

    def read(self, name: str) -> bytes | None:
        path = self._root / name
        return path.read_bytes() if path.exists() else None

    def write(self, name: str, data: bytes) -> None:
        path = self._root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def delete(self, name: str) -> None:
        (self._root / name).unlink(missing_ok=True)


class BlobStore(VectorStore):
    """One JSON object per doc_id: {"meta": {...}, "chunks": [{id, page, text, metadata, vector}]}."""

    def __init__(self, embedder: Any, backend: Any | None = None) -> None:
        self._embedder = embedder
        if backend is None:
            if os.environ.get("BLOB_READ_WRITE_TOKEN"):
                backend = _BlobBackend()
            else:
                backend = _FolderBackend(Path(os.environ.get("BLOB_LOCAL_DIR", ".blobstore")))
        self._backend = backend
        self._cache: dict[str, dict[str, Any]] = {}
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ objects

    @staticmethod
    def _name(doc_id: str) -> str:
        if not doc_id.isalnum():
            raise StoreError(f"Invalid doc_id {doc_id!r}")
        return f"{PREFIX}/{doc_id}.json"

    def _load(self, doc_id: str) -> dict[str, Any] | None:
        with self._lock:
            if doc_id in self._cache:
                return self._cache[doc_id]
        try:
            raw = self._backend.read(self._name(doc_id))
        except StoreError:
            raise
        except Exception as exc:
            raise StoreError(f"Cannot read the index of {doc_id}: {exc}") from exc
        if raw is None:
            return None
        record = json.loads(raw)
        with self._lock:
            self._cache[doc_id] = record
        return record

    def _save(self, doc_id: str, record: dict[str, Any]) -> None:
        try:
            self._backend.write(self._name(doc_id), json.dumps(record).encode("utf-8"))
        except Exception as exc:
            raise StoreError(f"Cannot write the index of {doc_id}: {exc}") from exc
        with self._lock:
            self._cache[doc_id] = record

    # ------------------------------------------------------------------ VectorStore

    def add(self, chunks: list[Chunk]) -> None:
        """Embed chunks and replace each document's index."""
        if not chunks:
            return
        pairs = self._embedder.embed(chunks)
        by_doc: dict[str, list[dict[str, Any]]] = {}
        for chunk, vector in pairs:
            by_doc.setdefault(chunk.doc_id, []).append(
                {
                    "id": chunk.id,
                    "page": chunk.page,
                    "text": chunk.text,
                    "metadata": {k: str(v) for k, v in chunk.metadata.items()},
                    "vector": [round(x, 6) for x in vector],
                }
            )
        for doc_id, items in by_doc.items():
            old = self._load(doc_id) or {}
            self._save(doc_id, {"meta": old.get("meta", {}), "chunks": items})

    def search(self, query: str, k: int, filter: dict[str, Any] | None = None) -> list[Chunk]:
        _, pairs = self.search_with_vectors(query, k, filter)
        return [chunk for chunk, _ in pairs]

    def search_with_vectors(
        self, query: str, k: int, filter: dict[str, Any] | None = None
    ) -> tuple[list[float] | None, list[tuple[Chunk, list[float] | None]]]:
        """Rank the chunks of the filtered document(s) by cosine similarity."""
        if not 1 <= k <= MAX_K:
            raise ValueError(f"k must be between 1 and {MAX_K}; got {k}")
        filter = dict(filter or {})
        doc_ids = filter.pop("doc_id", None)
        if doc_ids is None:
            raise StoreError("BlobStore searches need a doc_id filter")
        doc_ids = doc_ids if isinstance(doc_ids, list) else [doc_ids]
        query_vector = self._embedder.embed_query(query or " ")
        scored: list[tuple[float, Chunk, list[float]]] = []
        for doc_id in doc_ids:
            for item in (self._load(str(doc_id)) or {}).get("chunks", []):
                meta = item["metadata"]
                if any(
                    meta.get(key) not in ([str(v) for v in value] if isinstance(value, list) else [str(value)])
                    for key, value in filter.items()
                ):
                    continue
                chunk = Chunk(
                    id=item["id"], doc_id=str(doc_id), page=item["page"], text=item["text"], metadata=meta
                )
                scored.append((_cosine(query_vector, item["vector"]), chunk, item["vector"]))
        scored.sort(key=lambda entry: entry[0], reverse=True)
        return query_vector, [(chunk, vector) for _, chunk, vector in scored[:k]]

    def exists(self, doc_id: str) -> bool:
        record = self._load(doc_id)
        return bool(record and record.get("chunks"))

    def delete(self, doc_id: str) -> None:
        try:
            self._backend.delete(self._name(doc_id))
        except Exception as exc:
            raise StoreError(f"Cannot delete the index of {doc_id}: {exc}") from exc
        with self._lock:
            self._cache.pop(doc_id, None)

    # ------------------------------------------------------------------ document metadata

    def save_meta(self, doc_id: str, meta: dict[str, Any]) -> None:
        """Store document metadata (pages, OCR...) next to its chunks."""
        record = self._load(doc_id) or {"chunks": []}
        self._save(doc_id, {**record, "meta": meta})

    def load_meta(self, doc_id: str) -> dict[str, Any] | None:
        record = self._load(doc_id)
        return (record or {}).get("meta") or None
