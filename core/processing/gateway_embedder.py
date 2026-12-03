"""Embeddings through an OpenAI-compatible /embeddings API (Vercel AI Gateway by default).

Same interface as TextEmbedder, without PyTorch: used where a 1 GB local model cannot run
(Vercel Functions). The model is multilingual, like multilingual-e5-base.
"""

from __future__ import annotations

import os
import time

import httpx

from core.gateway_auth import gateway_key
from core.models import Chunk

DEFAULT_URL = "https://ai-gateway.vercel.sh/v1"
DEFAULT_MODEL = "openai/text-embedding-3-small"
BATCH = 64


class GatewayEmbedder:
    """Normalised embeddings from a hosted model.

    ``EMBEDDINGS_BASE_URL`` (default: Vercel AI Gateway), ``EMBEDDINGS_API_KEY`` (falls back
    to ``AI_GATEWAY_API_KEY``) and ``EMBEDDINGS_MODEL``.
    """

    def __init__(self) -> None:
        self.base_url = os.environ.get("EMBEDDINGS_BASE_URL", DEFAULT_URL).rstrip("/")
        model = os.environ.get("EMBEDDINGS_MODEL", "")
        custom_api = "EMBEDDINGS_BASE_URL" in os.environ
        usable = model and "e5" not in model and (custom_api or "/" in model)
        self.model_name = model if usable else DEFAULT_MODEL

    @property
    def api_key(self) -> str:
        """Read at call time: on Vercel the OIDC token changes from request to request."""
        key = os.environ.get("EMBEDDINGS_API_KEY") or gateway_key()
        if not key:
            raise RuntimeError("embeddings: set AI_GATEWAY_API_KEY (or EMBEDDINGS_API_KEY)")
        return key

    def embed(self, chunks: list[Chunk]) -> list[tuple[Chunk, list[float]]]:
        """Embed chunks as passages; raises ValueError on empty chunk text."""
        for chunk in chunks:
            if not chunk.text.strip():
                raise ValueError(f"Chunk {chunk.id} has empty text")
        vectors = self.embed_texts([c.text for c in chunks])
        return list(zip(chunks, vectors, strict=True))

    def embed_query(self, query: str) -> list[float]:
        """Embed a search query."""
        return self.embed_texts([query or " "])[0]

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """Embed raw strings, in batches, and L2-normalise the vectors."""
        vectors: list[list[float]] = []
        for start in range(0, len(texts), BATCH):
            vectors.extend(self._call(texts[start : start + BATCH]))
        return [_normalise(v) for v in vectors]

    def _call(self, texts: list[str]) -> list[list[float]]:
        try:
            for attempt in range(5):  # retry when the provider is busy
                response = httpx.post(
                    f"{self.base_url}/embeddings",
                    json={"model": self.model_name, "input": texts},
                    headers={"Authorization": f"Bearer {self.api_key}"},
                    timeout=120,
                )
                if response.status_code not in (429, 500, 503) or attempt == 4:
                    break
                time.sleep(2 * 2**attempt)
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            raise RuntimeError(
                f"embeddings: HTTP {exc.response.status_code}: {exc.response.text[:300]}"
            ) from exc
        except Exception as exc:
            raise RuntimeError(f"embeddings: {exc}") from exc
        items = response.json()["data"]
        # Some providers (Gemini) omit "index": keep the order they return then.
        data = sorted(items, key=lambda item: item.get("index", 0)) if all(
            "index" in item for item in items
        ) else items
        return [list(map(float, item["embedding"])) for item in data]


def _normalise(vector: list[float]) -> list[float]:
    norm = sum(x * x for x in vector) ** 0.5 or 1.0
    return [x / norm for x in vector]
