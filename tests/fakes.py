"""Test doubles: a deterministic embedder, an in-memory store and a scripted LLM backend."""

from __future__ import annotations

import hashlib
import math
from typing import Any

from core.models import Chunk
from core.store import VectorStore

DIM = 32


def fake_vector(text: str) -> list[float]:
    """Deterministic bag-of-words vector, so similar texts get similar vectors."""
    vector = [0.0] * DIM
    for word in text.lower().replace("query:", "").replace("passage:", "").split():
        digest = hashlib.md5(word.strip(".,:;()[]").encode()).digest()
        vector[digest[0] % DIM] += 1.0
    norm = math.sqrt(sum(v * v for v in vector)) or 1.0
    return [v / norm for v in vector]


class FakeEmbedder:
    """Same interface as TextEmbedder, without loading a model."""

    VECTOR_DIM = DIM

    def embed(self, chunks: list[Chunk]) -> list[tuple[Chunk, list[float]]]:
        for chunk in chunks:
            if not chunk.text.strip():
                raise ValueError("empty chunk")
        return [(c, fake_vector(c.text)) for c in chunks]

    def embed_query(self, query: str) -> list[float]:
        return fake_vector(query)

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        return [fake_vector(t) for t in texts]


class MemoryStore(VectorStore):
    """In-memory VectorStore with vectors, for retriever and engine tests."""

    def __init__(self) -> None:
        self.chunks: dict[str, Chunk] = {}
        self.last_filter: dict[str, Any] | None = None

    def add(self, chunks: list[Chunk]) -> None:
        for doc_id in {c.doc_id for c in chunks}:
            self.delete(doc_id)
        for chunk in chunks:
            self.chunks[chunk.id] = chunk

    def _matching(self, filter: dict[str, Any] | None) -> list[Chunk]:
        self.last_filter = filter
        items = list(self.chunks.values())
        for key, value in (filter or {}).items():
            allowed = {str(v) for v in value} if isinstance(value, list) else {str(value)}
            items = [c for c in items if c.metadata.get(key) in allowed]
        return items

    def search(self, query: str, k: int, filter: dict[str, Any] | None = None) -> list[Chunk]:
        return [c for c, _ in self.search_with_vectors(query, k, filter)[1]]

    def search_with_vectors(self, query: str, k: int, filter: dict[str, Any] | None = None):
        q = fake_vector(query)
        scored = sorted(
            self._matching(filter),
            key=lambda c: -sum(a * b for a, b in zip(q, fake_vector(c.text), strict=True)),
        )
        return q, [(c, fake_vector(c.text)) for c in scored[:k]]

    def exists(self, doc_id: str) -> bool:
        return any(c.doc_id == doc_id for c in self.chunks.values())

    def delete(self, doc_id: str) -> None:
        self.chunks = {k: c for k, c in self.chunks.items() if c.doc_id != doc_id}


class ScriptedBackend:
    """LLM backend that returns queued answers and records every prompt."""

    name = "scripted"

    def __init__(self, *answers: str) -> None:
        self.answers = list(answers)
        self.prompts: list[str] = []

    def complete(self, prompt: str, json_schema: dict[str, Any] | None = None) -> str:
        self.prompts.append(prompt)
        if not self.answers:
            raise AssertionError("ScriptedBackend ran out of answers")
        return self.answers.pop(0)
