"""Builds the single Engine shared by the API, the MCP server and the Gradio UI."""

from __future__ import annotations

import logging
import os
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

from core.engine import Engine
from core.llm.client import LLMClient
from core.packs import load_packs
from core.processing.embedder import TextEmbedder
from core.rag.retriever import Retriever
from core.store.chroma_store import ChromaStore

ROOT = Path(__file__).resolve().parent.parent
APPS_DIR = ROOT / "apps"
UPLOAD_DIR = ROOT / "data" / "uploads"

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")


@lru_cache(maxsize=1)
def build_engine() -> Engine:
    """Create the process-wide Engine: embedder, Chroma store, retriever, packs, LLM."""
    load_dotenv(ROOT / ".env")
    embedder = TextEmbedder()
    store = ChromaStore(embedder)
    return Engine(
        store=store,
        retriever=Retriever(store),
        packs=load_packs(APPS_DIR),
        llm=LLMClient(),
        metadata_path=ROOT / os.environ.get("CHROMA_PATH", ".chroma") / "documents.json",
    )
