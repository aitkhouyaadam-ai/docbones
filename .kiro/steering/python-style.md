# Python Style & Tech Stack Rules

## Runtime & Tooling
- Python 3.11+ only. Use `uv` for dependency management and virtual environments.
- `ruff` for linting and formatting — no other formatters.
- `pytest` for all tests. Test files mirror the source tree under `tests/`.
- Full type hints on every function and method signature; `Any` is a last resort, not a default.

## Data Models
- **Pydantic v2** for every data model, request body, and response schema — no dataclasses or TypedDict for domain objects.
- Use `model_validator` and `field_validator` instead of `__init__` overrides.
- Never use `dict` as a substitute for a typed model.

## Document Parsing Libraries
- PDF: **PyMuPDF** (`fitz`). Page with < 50 chars → render at 300 dpi → **pytesseract** (languages: `fra+eng`).
- DOCX: **python-docx**.
- XLSX / CSV: **pandas** + **openpyxl**.

## Embeddings & Vector Store
- Embeddings model: `intfloat/multilingual-e5-base` via **sentence-transformers**.
- Vector store: **Chroma** — always accessed through the `VectorStore` abstract interface in `core/store/`.
- Never call Chroma directly outside `core/store/chroma_store.py`.

## LLM
- Default: **Amazon Bedrock** (Claude). Fallback: **Ollama**.
- Model IDs and all credentials come from environment variables only — never hard-coded.
- LLM access is only through `core/llm/client.py`.

## Web / API / UI
- **FastAPI** for the HTTP API. All request/response models are Pydantic v2.
- **FastMCP** for the MCP server.
- **Gradio** for the UI.

## Code Quality Rules
- No hard-coded secrets, URLs, or magic strings — use env vars or constants modules.
- No global mutable state. Singletons (registry, vector store) are injected, not imported.
- Functions stay small (target ≤ 30 lines). One responsibility per function.
- Docstrings on every public function and class (one-line summary + params/returns for non-trivial ones).
- No domain logic in the engine layer (`core/`). Domain logic belongs exclusively in App Packs (`apps/`).
