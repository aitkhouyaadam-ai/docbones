"""DocBones MCP server (FastMCP, stdio).

Tools: ``ingest``, ``ask``, ``run_task`` and one ``{app}_{task}`` tool per App Pack task.
Run with: ``uv run python mcp_server.py`` (Kiro starts it from .kiro/settings/mcp.json).

The engine (and its embeddings model) is created on the first tool call, so the server
answers the MCP handshake immediately.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastmcp import FastMCP

from core.bootstrap import APPS_DIR, build_engine
from core.engine import Engine
from core.packs import load_packs, register_mcp_tools

MAX_PATH = 4096
MAX_QUESTION = 2048


class LazyEngine:
    """Forwards attribute access to the shared Engine, building it on first use."""

    def __getattr__(self, name: str) -> Any:
        return getattr(build_engine(), name)


def _error(message: str) -> dict[str, Any]:
    return {"error": message}


def create_server(engine: Engine | LazyEngine | None = None) -> FastMCP:
    """Create the MCP server with the generic tools and every App Pack tool."""
    engine = engine or LazyEngine()
    mcp = FastMCP(
        "DocBones",
        instructions="Document intelligence: ingest files, then ask or run App Pack tasks.",
    )

    @mcp.tool
    def ingest(path: str) -> dict[str, Any]:
        """Ingest a PDF, DOCX, XLSX or CSV file from disk and return its doc_id."""
        if not 1 <= len(path) <= MAX_PATH:
            return _error("path must be 1-4096 characters")
        file = Path(path).expanduser()
        if not file.is_file():
            return _error(f"file not found: {path}")
        try:
            return {"doc_id": engine.ingest(file)}
        except Exception as exc:
            return _error(f"ingestion failed: {exc}")

    @mcp.tool
    def ask(doc_id: str, question: str) -> dict[str, Any]:
        """Ask a question about an ingested document; the answer cites pages."""
        if not 1 <= len(question) <= MAX_QUESTION:
            return _error("question must be 1-2048 characters")
        try:
            return engine.ask(doc_id, question).model_dump()
        except Exception as exc:
            return _error(str(exc))

    @mcp.tool
    def run_task(app: str, task: str, doc_id: str, question: str = "") -> dict[str, Any]:
        """Run any App Pack task (see the {app}_{task} tools for the list)."""
        try:
            return engine.run_task_response(app, task, doc_id, question or None)
        except Exception as exc:
            return _error(str(exc))

    register_mcp_tools(load_packs(APPS_DIR), mcp, engine)  # type: ignore[arg-type]
    return mcp


if __name__ == "__main__":
    create_server().run()
