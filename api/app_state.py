"""Application singletons for DocBones API.

Singletons are initialised once at startup and injected into route handlers.
This module is the single point of truth for the live application state.
"""

from __future__ import annotations

from pathlib import Path

from core.engine import Engine
from core.packs import load_packs
from core.processing.embedder import TextEmbedder
from core.rag.retriever import Retriever
from core.store.chroma_store import ChromaStore


def build_engine(apps_dir: Path | None = None) -> Engine:
    """Construct and return the production Engine with all dependencies wired.

    Args:
        apps_dir: Override for the apps directory (defaults to CWD/apps).

    Returns:
        Fully configured Engine instance.
    """
    embedder = TextEmbedder()
    store = ChromaStore(embedder=embedder)
    retriever = Retriever(store=store)
    packs = load_packs(apps_dir)
    return Engine(store=store, retriever=retriever, packs=packs)
