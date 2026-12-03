"""Chroma-backed VectorStore. The only module in the codebase that imports chromadb."""

from __future__ import annotations

import os
from typing import Any

import chromadb

from core.exceptions import StoreError
from core.models import Chunk
from core.processing.embedder import TextEmbedder
from core.store import VectorStore

DEFAULT_COLLECTION = "docbones"
DEFAULT_PATH = ".chroma"
MAX_K = 50


class ChromaStore(VectorStore):
    """VectorStore backed by a persistent Chroma collection (cosine distance).

    Args:
        embedder: Embedder used for both chunks and queries.
        collection_name: Defaults to the ``CHROMA_COLLECTION`` env var, then "docbones".
        persist_path: Defaults to the ``CHROMA_PATH`` env var, then ".chroma".
    """

    def __init__(
        self,
        embedder: TextEmbedder,
        collection_name: str | None = None,
        persist_path: str | None = None,
    ) -> None:
        self._embedder = embedder
        name = collection_name or os.environ.get("CHROMA_COLLECTION", DEFAULT_COLLECTION)
        path = persist_path or os.environ.get("CHROMA_PATH", DEFAULT_PATH)
        try:
            client = chromadb.PersistentClient(path=path)
            self._collection = client.get_or_create_collection(
                name=name, metadata={"hnsw:space": "cosine"}
            )
        except Exception as exc:
            raise StoreError(f"Cannot open Chroma collection {name!r} at {path!r}: {exc}") from exc

    def add(self, chunks: list[Chunk]) -> None:
        """Embed and store chunks, replacing any older chunks of the same doc_ids."""
        if not chunks:
            return
        pairs = self._embedder.embed(chunks)
        try:
            for doc_id in {c.doc_id for c in chunks}:
                self._collection.delete(where={"doc_id": doc_id})
            self._collection.add(
                ids=[c.id for c, _ in pairs],
                embeddings=[v for _, v in pairs],
                documents=[c.text for c, _ in pairs],
                metadatas=[dict(c.metadata) for c, _ in pairs],
            )
        except Exception as exc:
            raise StoreError(f"Cannot add chunks to Chroma: {exc}") from exc

    def search(self, query: str, k: int, filter: dict[str, Any] | None = None) -> list[Chunk]:
        """Return up to k chunks ranked by cosine similarity."""
        _, pairs = self.search_with_vectors(query, k, filter)
        return [chunk for chunk, _ in pairs]

    def search_with_vectors(
        self, query: str, k: int, filter: dict[str, Any] | None = None
    ) -> tuple[list[float] | None, list[tuple[Chunk, list[float] | None]]]:
        """Return the query vector and up to k (chunk, vector) pairs."""
        if not 1 <= k <= MAX_K * 4:
            raise ValueError(f"k must be between 1 and {MAX_K * 4}; got {k}")
        query_vector = self._embedder.embed_query(query or " ")
        try:
            result = self._collection.query(
                query_embeddings=[query_vector],
                n_results=k,
                where=self._where(filter),
                include=["documents", "metadatas", "embeddings"],
            )
        except Exception as exc:
            raise StoreError(f"Chroma search failed: {exc}") from exc
        return query_vector, self._to_pairs(result)

    def exists(self, doc_id: str) -> bool:
        """Return True if at least one chunk with doc_id is stored."""
        try:
            found = self._collection.get(where={"doc_id": doc_id}, limit=1)
        except Exception as exc:
            raise StoreError(f"Chroma lookup failed: {exc}") from exc
        return bool(found["ids"])

    def delete(self, doc_id: str) -> None:
        """Delete every chunk of doc_id (no-op when absent)."""
        try:
            self._collection.delete(where={"doc_id": doc_id})
        except Exception as exc:
            raise StoreError(f"Chroma delete failed: {exc}") from exc

    @staticmethod
    def _where(filter: dict[str, Any] | None) -> dict[str, Any] | None:
        """Convert a flat {key: value} filter into a Chroma where clause."""
        if not filter:
            return None
        clauses = []
        for key, value in filter.items():
            if isinstance(value, list):
                clauses.append({key: {"$in": [str(v) for v in value]}})
            else:
                clauses.append({key: str(value)})
        return clauses[0] if len(clauses) == 1 else {"$and": clauses}

    @staticmethod
    def _to_pairs(result: dict[str, Any]) -> list[tuple[Chunk, list[float] | None]]:
        """Turn a Chroma query result into (Chunk, vector) pairs."""
        ids = result["ids"][0] if result.get("ids") else []
        docs = result["documents"][0]
        metas = result["metadatas"][0]
        embeddings = result.get("embeddings")
        vectors = embeddings[0] if embeddings is not None else [None] * len(ids)
        pairs: list[tuple[Chunk, list[float] | None]] = []
        for chunk_id, text, meta, vector in zip(ids, docs, metas, vectors, strict=False):
            meta = {key: str(value) for key, value in (meta or {}).items()}
            chunk = Chunk(
                id=chunk_id,
                doc_id=meta.get("doc_id", "unknown"),
                page=int(meta.get("page", "1")),
                text=text,
                metadata=meta,
            )
            pairs.append((chunk, list(map(float, vector)) if vector is not None else None))
        return pairs
