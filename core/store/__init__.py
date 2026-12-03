"""Vector store interface. Engine code depends on this, never on Chroma directly."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from core.models import Chunk


class VectorStore(ABC):
    """Abstract interface for vector storage and retrieval."""

    @abstractmethod
    def add(self, chunks: list[Chunk]) -> None:
        """Persist chunks with their embeddings, replacing older chunks of the same doc_id."""

    @abstractmethod
    def search(self, query: str, k: int, filter: dict[str, Any] | None = None) -> list[Chunk]:
        """Return at most k chunks ranked by cosine similarity to query."""

    @abstractmethod
    def exists(self, doc_id: str) -> bool:
        """Return True if at least one chunk with doc_id is stored."""

    @abstractmethod
    def delete(self, doc_id: str) -> None:
        """Remove all chunks for doc_id. No-op if doc_id is not stored."""

    def search_with_vectors(
        self, query: str, k: int, filter: dict[str, Any] | None = None
    ) -> tuple[list[float] | None, list[tuple[Chunk, list[float] | None]]]:
        """Return the query vector and (chunk, vector) pairs; used for MMR re-ranking.

        The default implementation has no vectors, so the retriever keeps the store's order.
        """
        return None, [(chunk, None) for chunk in self.search(query, k, filter)]
