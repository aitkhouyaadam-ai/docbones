"""Retriever: top-k*4 candidate fetch, MMR re-ranking, citation annotation."""

from __future__ import annotations

import math
from typing import Any

from core.models import Chunk
from core.store import VectorStore

CANDIDATE_FACTOR = 4


def _cosine(a: list[float], b: list[float]) -> float:
    """Cosine similarity of two vectors."""
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return dot / norm if norm else 0.0


class Retriever:
    """Retrieve relevant chunks and tag each with a ``[doc_id, page N]`` citation."""

    def __init__(self, store: VectorStore) -> None:
        self._store = store

    def retrieve(self, query: str, k: int, filter: dict[str, Any] | None = None) -> list[Chunk]:
        """Fetch up to k*4 candidates, re-rank with MMR, and return the top k annotated.

        Args:
            query: Search query.
            k: Number of chunks to return.
            filter: Metadata filter passed unchanged to the store.

        Returns:
            At most k chunks (fewer if fewer are stored), each with a citation suffix.
        """
        query_vector, pairs = self._store.search_with_vectors(query, k * CANDIDATE_FACTOR, filter)
        if query_vector is None or any(vector is None for _, vector in pairs):
            selected = [chunk for chunk, _ in pairs[:k]]
        else:
            selected = self._mmr(pairs, query_vector, k)  # type: ignore[arg-type]
        return [self._annotate(chunk) for chunk in selected]

    def _mmr(
        self,
        candidates: list[tuple[Chunk, list[float]]],
        query_embedding: list[float],
        k: int,
        lambda_: float = 0.5,
    ) -> list[Chunk]:
        """Maximal Marginal Relevance: balance relevance (lambda_=1) and diversity (0)."""
        remaining = list(candidates)
        selected: list[tuple[Chunk, list[float]]] = []
        while remaining and len(selected) < k:
            best = max(
                remaining, key=lambda c: self._mmr_score(c, selected, query_embedding, lambda_)
            )
            selected.append(best)
            remaining.remove(best)
        return [chunk for chunk, _ in selected]

    @staticmethod
    def _mmr_score(
        candidate: tuple[Chunk, list[float]],
        selected: list[tuple[Chunk, list[float]]],
        query_embedding: list[float],
        lambda_: float,
    ) -> float:
        """MMR score of one candidate given the already selected chunks."""
        relevance = _cosine(candidate[1], query_embedding)
        redundancy = max((_cosine(candidate[1], s[1]) for s in selected), default=0.0)
        return lambda_ * relevance - (1 - lambda_) * redundancy

    @staticmethod
    def _annotate(chunk: Chunk) -> Chunk:
        """Return a copy of chunk with ``[<doc_id>, page <N>]`` appended to its text."""
        doc_id = chunk.metadata.get("doc_id") or "unknown"
        page = chunk.metadata.get("page") or "unknown"
        return chunk.model_copy(update={"text": f"{chunk.text} [{doc_id}, page {page}]"})
