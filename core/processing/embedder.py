"""Multilingual embeddings with intfloat/multilingual-e5-base.

E5 models expect a ``"passage: "`` prefix on indexed text and a ``"query: "`` prefix on
search queries; both are added here so callers never have to know.
"""

from __future__ import annotations

import os
from typing import Any

from core.models import Chunk

_MODEL_CACHE: dict[str, Any] = {}


def _load_model(name: str) -> Any:
    """Load a sentence-transformers model at most once per process."""
    if name not in _MODEL_CACHE:
        try:
            from sentence_transformers import SentenceTransformer

            _MODEL_CACHE[name] = SentenceTransformer(name)
        except Exception as exc:
            raise RuntimeError(f"Cannot load embeddings model {name!r}: {exc}") from exc
    return _MODEL_CACHE[name]


class TextEmbedder:
    """Produce 768-dimensional normalised embeddings."""

    MODEL_NAME: str = "intfloat/multilingual-e5-base"
    VECTOR_DIM: int = 768

    def __init__(self, model_name: str | None = None) -> None:
        self.model_name = model_name or os.environ.get("EMBEDDINGS_MODEL") or self.MODEL_NAME
        self._model = _load_model(self.model_name)

    def embed(self, chunks: list[Chunk]) -> list[tuple[Chunk, list[float]]]:
        """Embed chunks as passages.

        Args:
            chunks: Chunks to embed.

        Returns:
            (chunk, vector) pairs in input order.

        Raises:
            ValueError: If any chunk text is empty or whitespace.
        """
        for chunk in chunks:
            if not chunk.text.strip():
                raise ValueError(f"Chunk {chunk.id} has empty text")
        vectors = self.embed_texts([f"passage: {c.text}" for c in chunks])
        return list(zip(chunks, vectors, strict=True))

    def embed_query(self, query: str) -> list[float]:
        """Embed a search query."""
        return self.embed_texts([f"query: {query}"])[0]

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """Embed raw strings (prefixes must already be applied)."""
        if not texts:
            return []
        vectors = self._model.encode(texts, normalize_embeddings=True)
        return [list(map(float, v)) for v in vectors]
