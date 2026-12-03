# Design Document

## Overview

DocBones is a domain-agnostic document-intelligence engine. Its single job is to ingest
files, index their content in a vector store, and answer questions about them — always
returning schema-validated JSON with page-level citations. All domain knowledge lives in
**App Packs** (`apps/<name>/`); the engine never inspects the content of a document
beyond chunking and embedding it.

The design follows strict layer boundaries:

- **`core/`** — domain-agnostic engine. No business logic.
- **`apps/*/`** — App Packs. All domain logic.
- **`api/`**, **`mcp_server.py`**, **`ui_gradio.py`** — delivery surfaces that wire `core/` to callers.

Technology choices are fixed by project rules: Python 3.11+, Pydantic v2, FastAPI,
FastMCP, Gradio, Chroma, `intfloat/multilingual-e5-base` sentence-transformers,
Amazon Bedrock (default) / Ollama (fallback), PyMuPDF + pytesseract, python-docx,
pandas + openpyxl, uv, ruff, pytest + hypothesis.

---

## Architecture

### Repository Layout

```
docbones/
  core/
    models.py               # Document, Page, Chunk, Citation, AnswerWithCitations, DocType
    registry.py             # BaseLoader, @register_loader, load_any()
    loaders/
      pdf.py                # PyMuPDF + pytesseract OCR
      docx.py               # python-docx
      excel.py              # pandas + openpyxl (XLSX and CSV)
    processing/
      cleaner.py            # Header/footer strip, whitespace norm, hyphen join
      chunker.py            # 600-word recursive split, 100-word overlap
      embedder.py           # intfloat/multilingual-e5-base singleton
    store/
      __init__.py           # VectorStore abstract class
      chroma_store.py       # ChromaStore (only file allowed to import chromadb)
    rag/
      retriever.py          # top-k*4 fetch, MMR re-rank, citation suffix
    llm/
      client.py             # complete(), complete_json(), backend selection
    packs.py                # Pack discovery, validation, route/tool/tab registration
    engine.py               # ingest(), ask(), run_task()
  apps/
    legal/                  # App Pack: "The Crypt Keeper"
    academic/               # App Pack: "The Grimoire"
  api/
    main.py                 # FastAPI application
  mcp_server.py             # FastMCP server
  ui_gradio.py              # Gradio UI
  tests/
    unit/                   # Unit tests mirroring core/ structure
    property/               # Hypothesis property tests mirroring core/ structure
    integration/            # Phase gate integration tests
    smoke/                  # Auto-generated smoke tests per App Pack
  data/
    samples/                # One sample per file format
  pyproject.toml
  .env.example
  README.md
  LICENSE
```

### Component Overview

```mermaid
graph TD
    subgraph Delivery
        API["api/main.py (FastAPI)"]
        MCP["mcp_server.py (FastMCP)"]
        UI["ui_gradio.py (Gradio)"]
    end

    subgraph Core
        ENG["core/engine.py"]
        PACKS["core/packs.py"]
        REG["core/registry.py"]
        LPDF["core/loaders/pdf.py"]
        LDOCX["core/loaders/docx.py"]
        LXLS["core/loaders/excel.py"]
        CLEAN["core/processing/cleaner.py"]
        CHUNK["core/processing/chunker.py"]
        EMBED["core/processing/embedder.py"]
        STORE["core/store/chroma_store.py"]
        RET["core/rag/retriever.py"]
        LLM["core/llm/client.py"]
        MODELS["core/models.py"]
    end

    subgraph AppPacks
        LEGAL["apps/legal/"]
        ACAD["apps/academic/"]
    end

    API --> ENG
    MCP --> ENG
    UI --> ENG
    PACKS --> ENG
    ENG --> REG
    ENG --> CLEAN
    ENG --> CHUNK
    ENG --> EMBED
    ENG --> STORE
    ENG --> RET
    ENG --> LLM
    REG --> LPDF
    REG --> LDOCX
    REG --> LXLS
    PACKS --> LEGAL
    PACKS --> ACAD
    PACKS --> API
    PACKS --> MCP
    PACKS --> UI
    MODELS -.-> ENG
    MODELS -.-> LPDF
    MODELS -.-> LDOCX
    MODELS -.-> LXLS
    MODELS -.-> CHUNK
    MODELS -.-> EMBED
    MODELS -.-> STORE
    MODELS -.-> RET
    MODELS -.-> LLM
```

---

## Data Flow

### Ingestion Pipeline

```mermaid
sequenceDiagram
    participant Caller
    participant Engine as core/engine.py
    participant FS as filesystem
    participant Registry as core/registry.py
    participant Loader as Loader (pdf/docx/excel)
    participant Cleaner as core/processing/cleaner.py
    participant Chunker as core/processing/chunker.py
    participant Embedder as core/processing/embedder.py
    participant Store as core/store/chroma_store.py

    Caller->>Engine: ingest(path)
    Engine->>FS: read raw bytes
    Engine->>Engine: sha256(bytes) → doc_id
    Engine->>Store: exists(doc_id)?
    alt already indexed
        Store-->>Engine: True
        Engine-->>Caller: doc_id (cached)
    else not indexed
        Store-->>Engine: False
        Engine->>Registry: load_any(path)
        Registry->>Loader: load(path) → Document
        Loader-->>Registry: Document
        Registry-->>Engine: Document
        loop per Page
            Engine->>Cleaner: clean(page.text, context) → str
        end
        Engine->>Chunker: chunk(pages) → list[Chunk]
        Engine->>Embedder: embed(chunks) → list[Chunk with vectors]
        Engine->>Store: add(chunks)
        Engine->>Engine: status[doc_id] = "ready"
        Engine-->>Caller: doc_id
    end
```

### Query Pipeline (ask)

```mermaid
sequenceDiagram
    participant Caller
    participant Engine as core/engine.py
    participant Retriever as core/rag/retriever.py
    participant LLM as core/llm/client.py

    Caller->>Engine: ask(doc_id, question)
    Engine->>Engine: check doc_id exists
    Engine->>Retriever: retrieve(question, k=10, filter={doc_id})
    Retriever-->>Engine: list[Chunk] with [doc_id, page N] suffixes
    Engine->>Engine: build prompt from chunks + question
    Engine->>LLM: complete(prompt) → answer_text
    Engine->>Engine: parse citations from [*, page N] pattern
    alt no citation found
        Engine->>LLM: complete(retry_prompt) → answer_text
        Engine->>Engine: parse citations again
        alt still no citation
            Engine-->>Caller: AnswerWithCitations(answer="not found in document", citations=[])
        end
    end
    Engine-->>Caller: AnswerWithCitations(answer, citations)
```

### Task Pipeline (run_task)

```mermaid
sequenceDiagram
    participant Caller
    participant Engine as core/engine.py
    participant Packs as core/packs.py
    participant Retriever as core/rag/retriever.py
    participant LLM as core/llm/client.py

    Caller->>Engine: run_task(app, task, doc_id, question)
    Engine->>Packs: get TaskConfig(app, task)
    Packs-->>Engine: TaskConfig
    Engine->>Retriever: retrieve(question or "", k=task.k, filter=task.filter)
    Retriever-->>Engine: list[Chunk]
    Engine->>Engine: render prompt template ({context}, {question})
    Engine->>LLM: complete_json(prompt, task.output_class) → BaseModel
    alt python_check defined
        Engine->>Engine: task.python_check_fn(model)
        alt raises ValueError
            Engine-->>Caller: propagate ValueError
        end
    end
    Engine-->>Caller: validated output model
```

---

## Components and Interfaces

### core/models.py

All domain data structures as Pydantic v2 models. No methods beyond validators and
`to_text()`.

```python
from enum import Enum
from pydantic import BaseModel, field_validator, model_validator


class DocType(str, Enum):
    pdf = "pdf"
    docx = "docx"
    xlsx = "xlsx"
    csv = "csv"


class Page(BaseModel):
    number: int           # 1-based, minimum 1
    text: str             # 0–1,000,000 characters
    ocr_used: bool
    confidence: float     # 0.0–1.0 inclusive

    @model_validator(mode="after")
    def _enforce_confidence_on_native_text(self) -> "Page":
        """When ocr_used is False, confidence must be 1.0."""
        ...


class Chunk(BaseModel):
    id: str               # UUID str
    doc_id: str
    page: int             # minimum 1
    text: str             # 1–10,000 characters
    metadata: dict[str, str]

    @model_validator(mode="after")
    def _require_metadata_keys(self) -> "Chunk":
        """Raise ValueError if doc_id, page, or doc_type absent or None in metadata."""
        ...


class Document(BaseModel):
    id: str               # lowercase SHA-256 hex digest of raw file bytes
    filename: str         # 1–255 characters
    doc_type: DocType
    pages: list[Page]     # 1–10,000 items
    metadata: dict[str, str]

    @field_validator("id")
    @classmethod
    def _validate_sha256(cls, v: str) -> str:
        """Raise ValueError if v is not a 64-char lowercase hex string."""
        ...

    def to_text(self) -> str:
        """Concatenate page texts sorted ascending by page.number, separated by newline."""
        ...


class Citation(BaseModel):
    doc_id: str
    page: int             # minimum 1


class AnswerWithCitations(BaseModel):
    answer: str           # 1–100,000 characters
    citations: list[Citation]  # 0–1,000 items
```

### core/registry.py

Loader registry with decorator-based registration and format-dispatch.

```python
from pathlib import Path
from abc import ABC, abstractmethod
from core.models import Document

# Registry dict: lowercase extension → loader class
_REGISTRY: dict[str, type["BaseLoader"]] = {}


class BaseLoader(ABC):
    """Abstract base for all file loaders."""
    extensions: list[str]  # e.g. [".pdf"]

    @abstractmethod
    def load(self, path: Path) -> Document:
        """Load file at path and return a Document."""
        ...


def register_loader(cls: type[BaseLoader]) -> type[BaseLoader]:
    """
    Decorator that registers cls for each extension in cls.extensions.
    Raises ValueError if any extension is already registered by another class.
    """
    ...


def load_any(path: Path) -> Document:
    """
    Dispatch to the registered loader for path's extension.
    Falls back to MIME-type detection if extension lookup fails.
    Raises FileNotFoundError if path does not exist.
    Raises ValueError if no loader matches extension or MIME type.
    """
    ...
```

### core/loaders/pdf.py

```python
from pathlib import Path
from core.models import Document
from core.registry import BaseLoader, register_loader


@register_loader
class PDFLoader(BaseLoader):
    """
    Load a PDF file using PyMuPDF. Pages with fewer than 50 stripped characters
    are OCR'd at 300 dpi using pytesseract with languages 'fra+eng'.
    """
    extensions = [".pdf"]

    def load(self, path: Path) -> Document:
        """
        Returns Document with one Page per PDF page.
        Sets ocr_used=True and normalised confidence for OCR pages.
        Sets ocr_used=False, confidence=1.0 for text-native pages.
        Raises DocumentLoadError on corrupt file or OCR failure.
        """
        ...

    def _needs_ocr(self, raw_text: str) -> bool:
        """Return True if stripped text length is below the 50-character threshold."""
        ...

    def _ocr_page(self, page: "fitz.Page", page_number: int) -> tuple[str, float]:
        """
        Render page at 300 dpi, run pytesseract(lang='fra+eng').
        Returns (text, confidence_0_to_1).
        Raises DocumentLoadError on OCR failure.
        """
        ...
```

### core/loaders/docx.py

```python
from pathlib import Path
from core.models import Document
from core.registry import BaseLoader, register_loader


@register_loader
class DOCXLoader(BaseLoader):
    """
    Load a DOCX file using python-docx. Produces one Page per logical page boundary
    (w:lastRenderedPageBreak or explicit page-break paragraph). Falls back to one
    Page for the entire document if no boundary is found.
    """
    extensions = [".docx"]

    def load(self, path: Path) -> Document:
        """
        Returns Document with Pages carrying heading_level metadata where applicable.
        Table cells are joined with tabs; rows with newlines.
        Sets ocr_used=False, confidence=1.0 for every Page.
        Raises LoaderError on parse failure.
        """
        ...

    def _extract_heading_level(self, style_name: str) -> int | None:
        """Parse numeric suffix from Word heading style (e.g. 'Heading 2' → 2)."""
        ...

    def _table_to_text(self, table: "docx.table.Table") -> str:
        """Format table as tab-separated cells, newline-separated rows."""
        ...
```

### core/loaders/excel.py

```python
from pathlib import Path
from core.models import Document
from core.registry import BaseLoader, register_loader


@register_loader
class XLSXLoader(BaseLoader):
    """Load an XLSX file using pandas + openpyxl. One Page per sheet."""
    extensions = [".xlsx"]

    def load(self, path: Path) -> Document:
        """
        One Page per sheet (1-based number, sheet name as label).
        Each Page text: column header row + first 5 data rows + per-numeric-column stats.
        Raises LoaderError on file or sheet parse failure.
        """
        ...


@register_loader
class CSVLoader(BaseLoader):
    """Load a CSV file using pandas. Single Page."""
    extensions = [".csv"]

    def load(self, path: Path) -> Document:
        """
        One Page (number=1) for the entire file.
        Same text format as XLSXLoader sheets.
        Raises LoaderError on parse failure.
        """
        ...


def _sheet_to_text(df: "pd.DataFrame") -> str:
    """
    Format DataFrame as: header row + up to 5 data rows + numeric column stats
    (min, max, mean rounded to 2 decimal places). Returns empty stats section
    for empty DataFrames.
    """
    ...
```

### core/processing/cleaner.py

Steps applied in fixed order: (1) header/footer strip, (2) soft-hyphen join,
(3) whitespace normalisation, (4) paragraph boundary preservation.

```python
class TextCleaner:
    """
    Normalise raw page text before chunking.

    Args:
        compound_words: Optional set of known hyphenated compound words. When a
                        hard-hyphen-newline break produces a token in this set,
                        the hyphen is preserved. If None, all hard hyphens before
                        newlines are joined.
    """

    def __init__(self, compound_words: set[str] | None = None) -> None: ...

    def clean_pages(self, pages: list[tuple[int, str]]) -> list[tuple[int, str]]:
        """
        Clean a sequence of (page_number, text) pairs as a unit so header/footer
        detection can inspect consecutive pages. Returns cleaned pairs in original order.
        """
        ...

    def clean(self, text: str) -> str:
        """Clean a single text string (skips header/footer detection)."""
        ...

    def _strip_repeated_headers_footers(
        self, pages: list[tuple[int, str]]
    ) -> list[tuple[int, str]]:
        """
        Detect lines appearing in the same position (first/last non-empty) on
        3+ consecutive pages (case-sensitive exact match after strip). Remove them.
        """
        ...

    def _join_hyphens(self, text: str) -> str:
        """Join soft-hyphen and hard-hyphen line breaks into unsplit words."""
        ...

    def _normalise_whitespace(self, text: str) -> str:
        """Replace runs of spaces/tabs/NBSP/CR with a single ASCII space."""
        ...

    def _preserve_paragraphs(self, text: str) -> str:
        """Collapse 2+ consecutive newlines to exactly two newlines."""
        ...
```

### core/processing/chunker.py

```python
from core.models import Chunk, Page


class TextChunker:
    """
    Split cleaned page text into overlapping chunks.

    Default: max_words=600, overlap_words=100.
    Respects ATX headings (^#{1,6}\\s+\\S) and Setext headings as forced split points.
    """

    MAX_WORDS: int = 600
    OVERLAP_WORDS: int = 100

    def __init__(
        self,
        max_words: int = MAX_WORDS,
        overlap_words: int = OVERLAP_WORDS,
    ) -> None: ...

    def chunk(self, doc_id: str, doc_type: str, pages: list[Page]) -> list[Chunk]:
        """
        Process all pages in order. Returns list[Chunk] with UUIDs, correct doc_id
        and page provenance metadata. Returns [] for empty/whitespace input.
        """
        ...

    def _split_page(self, doc_id: str, doc_type: str, page: Page) -> list[Chunk]:
        """Split a single page's text into chunks, honoring heading boundaries."""
        ...

    def _is_heading(self, line: str) -> bool:
        """Return True if line is an ATX or Setext heading."""
        ...

    def _words(self, text: str) -> list[str]:
        """Tokenize text into words (split on whitespace)."""
        ...
```

### core/processing/embedder.py

```python
from core.models import Chunk


class TextEmbedder:
    """
    Produce 768-dimensional embeddings using intfloat/multilingual-e5-base.
    The sentence-transformers model is loaded once per process (singleton).
    """

    MODEL_NAME: str = "intfloat/multilingual-e5-base"
    VECTOR_DIM: int = 768

    def __init__(self) -> None:
        """Load the sentence-transformers model. Raises RuntimeError if load fails."""
        ...

    def embed(self, chunks: list[Chunk]) -> list[tuple[Chunk, list[float]]]:
        """
        Produce one 768-float embedding per chunk.
        Raises ValueError for any chunk with empty/whitespace text.
        Returns list of (chunk, embedding) pairs in input order.
        """
        ...
```

**Singleton pattern**: The `TextEmbedder` instance is created once at application
startup and injected wherever needed. It is never imported as a module-level global.

### core/store/\_\_init\_\_.py — VectorStore Abstract Interface

```python
from abc import ABC, abstractmethod
from core.models import Chunk


class VectorStore(ABC):
    """Abstract interface for vector storage and retrieval."""

    @abstractmethod
    def add(self, chunks: list[Chunk]) -> None:
        """Persist chunks with their embeddings. Overwrites existing chunks for same doc_id."""
        ...

    @abstractmethod
    def search(self, query: str, k: int, filter: dict | None = None) -> list[Chunk]:
        """Return at most k Chunks ranked by cosine similarity to query."""
        ...

    @abstractmethod
    def exists(self, doc_id: str) -> bool:
        """Return True if at least one chunk with doc_id is stored."""
        ...

    @abstractmethod
    def delete(self, doc_id: str) -> None:
        """Remove all chunks for doc_id. No-op if doc_id not found."""
        ...
```

### core/store/chroma_store.py

The **only** file in the codebase that imports `chromadb`.

```python
import chromadb  # only allowed import of chromadb in the entire codebase
from core.models import Chunk
from core.store import VectorStore


class ChromaStore(VectorStore):
    """
    VectorStore backed by Chroma. Collection name read from CHROMA_COLLECTION
    env var (default: "docbones"). Persistence path from CHROMA_PATH env var.
    """

    def __init__(self, collection_name: str, persist_path: str) -> None:
        """
        Connect to or create the Chroma collection.
        Raises StoreError if collection cannot be initialised.
        """
        ...

    def add(self, chunks: list[Chunk]) -> None:
        """
        Add chunks. Overwrites all existing chunks for a doc_id if any chunk in
        the list shares that doc_id. No-op for empty list. Raises StoreError on failure.
        """
        ...

    def search(self, query: str, k: int, filter: dict | None = None) -> list[Chunk]:
        """
        Embed query and return top-k chunks by cosine similarity.
        k must be 1–50 inclusive. Returns [] if filter matches nothing.
        Raises StoreError on failure.
        """
        ...

    def exists(self, doc_id: str) -> bool:
        """Return True iff at least one chunk with doc_id present. Raises StoreError."""
        ...

    def delete(self, doc_id: str) -> None:
        """Delete all chunks for doc_id. Silent no-op if not present. Raises StoreError."""
        ...
```

### core/rag/retriever.py

```python
from core.models import Chunk
from core.store import VectorStore


class Retriever:
    """
    Retrieve relevant chunks using top-k*4 fetch followed by MMR re-ranking.
    Annotates every returned chunk with a [doc_id, page N] citation suffix.
    """

    def __init__(self, store: VectorStore) -> None: ...

    def retrieve(
        self,
        query: str,
        k: int,
        filter: dict | None = None,
    ) -> list[Chunk]:
        """
        Fetch min(k*4, total_available) candidates, apply MMR, return top k.
        Each chunk's text is suffixed with '[<doc_id>, page <N>]'.
        Missing metadata fields are replaced with the literal string 'unknown'.
        """
        ...

    def _mmr(
        self,
        candidates: list[Chunk],
        query_embedding: list[float],
        k: int,
        lambda_: float = 0.5,
    ) -> list[Chunk]:
        """
        Maximal Marginal Relevance re-ranking.
        lambda_ balances relevance (1.0) vs diversity (0.0).
        """
        ...

    def _annotate(self, chunk: Chunk) -> Chunk:
        """Return a copy of chunk with citation suffix appended to text."""
        ...
```

### core/llm/client.py

The **only** file allowed to call Bedrock or Ollama APIs.

```python
from pydantic import BaseModel
from typing import Protocol


class LLMBackend(Protocol):
    """Protocol satisfied by BedrockBackend and OllamaBackend."""

    def complete(self, prompt: str) -> str:
        """Return plain-text completion."""
        ...


class BedrockBackend:
    """
    Amazon Bedrock (Claude) backend.
    Model ID from BEDROCK_MODEL_ID env var.
    AWS credentials from standard AWS env vars / IAM role.
    """

    def __init__(self) -> None: ...

    def complete(self, prompt: str) -> str:
        """Call Bedrock. Raises RuntimeError wrapping any SDK exception."""
        ...


class OllamaBackend:
    """
    Ollama backend.
    Base URL from OLLAMA_BASE_URL env var.
    Model ID from OLLAMA_MODEL_ID env var.
    """

    def __init__(self) -> None: ...

    def complete(self, prompt: str) -> str:
        """Call Ollama. Raises RuntimeError wrapping any SDK exception."""
        ...


def _select_backend() -> LLMBackend:
    """
    Read LLM_BACKEND env var (default: 'bedrock').
    Return OllamaBackend() if value is 'ollama', otherwise BedrockBackend().
    Called once at module import; result stored in _backend.
    """
    ...


def complete(prompt: str) -> str:
    """
    Call the active backend and return plain-text completion.
    Propagates backend exceptions as RuntimeError.
    """
    ...


def complete_json(prompt: str, schema: type[BaseModel]) -> BaseModel:
    """
    Request a JSON completion and validate against schema.
    On invalid JSON or Pydantic validation failure: send one correction prompt
    including the error details and retry once.
    If retry also fails: raise ValueError with the validation error.
    For any successful return: model.model_validate(model.model_dump()) passes.
    """
    ...
```

### core/packs.py — Pack Loader

```python
from pathlib import Path
from pydantic import BaseModel
from typing import Callable, Any


class TaskConfig(BaseModel):
    """Runtime representation of one task from app.yaml."""
    id: str
    prompt_path: Path
    output_class: type[BaseModel]
    retrieval_k: int
    retrieval_filter: dict[str, Any] | None
    python_check_fn: Callable[[BaseModel], None] | None


class PackConfig(BaseModel):
    """Runtime representation of one App Pack."""
    name: str
    display_name: str
    description: str
    disclaimer: str | None
    tasks: list[TaskConfig]

    model_config = {"arbitrary_types_allowed": True}


def load_packs(apps_dir: Path) -> dict[str, PackConfig]:
    """
    Glob apps_dir for */app.yaml. Validate each. Import schemas via importlib.
    Raise ValueError (naming the offending field/file/class) on any validation error.
    Log warning and return empty dict if no packs found.
    Returns dict keyed by pack name.
    """
    ...


def register_routes(
    packs: dict[str, PackConfig],
    app: "fastapi.FastAPI",
    engine: "Engine",
) -> None:
    """Register POST /{name}/{doc_id}/{task_id} for every task in every pack."""
    ...


def register_mcp_tools(
    packs: dict[str, PackConfig],
    mcp: "FastMCP",
    engine: "Engine",
) -> None:
    """Register MCP tool {name}_{task_id} for every task in every pack."""
    ...


def register_gradio_tabs(
    packs: dict[str, PackConfig],
    engine: "Engine",
) -> list["gr.Tab"]:
    """Return one Gradio Tab per pack, with one sub-section per task."""
    ...
```

### core/engine.py

```python
from pathlib import Path
from pydantic import BaseModel
from core.models import Document, AnswerWithCitations
from core.store import VectorStore
from core.rag.retriever import Retriever
from core.packs import PackConfig

# Ingestion status values
IngestionStatus = Literal["pending", "ready", "error"]


class Engine:
    """
    Central orchestrator. Coordinates ingestion and task execution.
    Holds references to injected singletons; contains no domain logic.
    """

    def __init__(
        self,
        store: VectorStore,
        retriever: Retriever,
        packs: dict[str, PackConfig],
    ) -> None: ...

    def ingest(self, path: Path) -> str:
        """
        Load → clean → chunk → embed → store. Returns doc_id (SHA-256 hex).
        Returns cached doc_id immediately if already indexed.
        Raises FileNotFoundError, DocumentLoadError, LoaderError, StoreError.
        """
        ...

    def get_status(self, doc_id: str) -> IngestionStatus:
        """Return current ingestion status for doc_id."""
        ...

    def ask(self, doc_id: str, question: str) -> AnswerWithCitations:
        """
        Retrieve chunks, build prompt, call LLM, parse citations.
        Retries once if no citation pattern found. Returns 'not found in document'
        with empty citations on second miss.
        Raises ValueError if doc_id not in store.
        """
        ...

    def run_task(
        self,
        app: str,
        task: str,
        doc_id: str,
        question: str | None = None,
    ) -> BaseModel:
        """
        Look up TaskConfig, retrieve chunks with task's k/filter, render prompt,
        call complete_json, optionally run python_check, return validated model.
        Raises ValueError for unknown app/task.
        Propagates python_check's ValueError unchanged.
        """
        ...

    def _build_citation_prompt(
        self, doc_id: str, question: str, chunks: list
    ) -> str: ...

    def _parse_citations(self, text: str) -> list: ...
```

---

## Data Models

### Model Validation Rules

| Model | Field | Validation |
|---|---|---|
| `Document` | `id` | 64 lowercase hex characters (SHA-256) |
| `Document` | `filename` | 1–255 characters |
| `Document` | `pages` | 1–10,000 items |
| `Page` | `number` | ≥ 1 |
| `Page` | `text` | 0–1,000,000 characters |
| `Page` | `confidence` | 0.0–1.0 inclusive |
| `Page` | `confidence` when `ocr_used=False` | forced to 1.0 by `model_validator` |
| `Chunk` | `page` | ≥ 1 |
| `Chunk` | `text` | 1–10,000 characters |
| `Chunk` | `metadata` | must contain `doc_id`, `page`, `doc_type` (all non-None) |
| `AnswerWithCitations` | `answer` | 1–100,000 characters |
| `AnswerWithCitations` | `citations` | 0–1,000 items |
| `Citation` | `page` | ≥ 1 |

### App Pack Runtime Models

```python
class TaskConfig(BaseModel):
    id: str                                           # snake_case task id
    prompt_path: Path                                 # resolved absolute path
    output_class: type[BaseModel]                     # imported from schemas.py
    retrieval_k: int                                  # 1–50
    retrieval_filter: dict[str, Any] | None
    python_check_fn: Callable[[BaseModel], None] | None
    model_config = {"arbitrary_types_allowed": True}

class PackConfig(BaseModel):
    name: str                                         # matches directory name
    display_name: str
    description: str
    disclaimer: str | None
    tasks: list[TaskConfig]
    model_config = {"arbitrary_types_allowed": True}
```

### Ingestion Status Tracking

Status is tracked in an in-memory `dict[str, IngestionStatus]` on the `Engine`
instance. The FastAPI background task writes `"ready"` or `"error"` after the
pipeline completes. Because the engine is a process singleton (injected at startup),
the dict remains consistent within a single process.

```
"pending"  →  ingestion started, pipeline not yet complete
"ready"    →  ingestion completed successfully
"error"    →  pipeline raised an exception
```

If persistence across restarts is later needed, the dict can be backed by a lightweight
SQLite file without changing the `Engine` interface.

### Error Hierarchy

```python
class DocBonesError(Exception):
    """Base class for all DocBones engine errors."""

class DocumentLoadError(DocBonesError):
    """PDF file corrupt or OCR failure."""

class LoaderError(DocBonesError):
    """DOCX, XLSX, or CSV parse failure."""

class StoreError(DocBonesError):
    """Chroma collection unavailable."""
```

`ValueError` is used for pack validation failures, unknown `doc_id`, and unknown
`app`/`task` names — these are programming errors that callers should handle explicitly.

---

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid
executions of a system — essentially, a formal statement about what the system should
do. Properties serve as the bridge between human-readable specifications and
machine-verifiable correctness guarantees.*

### Property 1: SHA-256 identity

*For any* sequence of raw bytes between 1 byte and 10 MB, the `Document.id` produced
by the ingestion pipeline SHALL equal the lowercase SHA-256 hex digest of exactly those
bytes.

**Validates: Requirements 1.8, 20.1**

---

### Property 2: Ingestion idempotency

*For any* file whose bytes are ingested twice, the second call SHALL return the same
`doc_id` as the first, and the total chunk count for that `doc_id` in the VectorStore
SHALL be identical after both calls.

**Validates: Requirements 9.2, 9.4, 9.5, 20.2**

---

### Property 3: Chunk metadata completeness

*For any* `Chunk` instance produced by the engine, the `metadata` dict SHALL contain
the keys `doc_id`, `page`, and `doc_type`, each mapped to a non-`None` value.

**Validates: Requirements 1.9, 20.3**

---

### Property 4: Retrieval filter isolation

*For any* `doc_id` filter value passed to `retrieve()`, every `Chunk` in the returned
list SHALL have a `metadata["doc_id"]` value exactly equal to the filter value. Zero
chunks with a different `doc_id` SHALL appear.

**Validates: Requirements 11.5, 20.4**

---

### Property 5: `complete_json` round-trip validity

*For any* call to `complete_json()` that returns without raising an exception, the
returned model SHALL satisfy `model.model_validate(model.model_dump())` without raising
a `ValidationError`.

**Validates: Requirements 12.9, 20.5**

---

### Property 6: `run_task` type correctness

*For any* call to `run_task()` that returns without raising an exception, the returned
object SHALL be an instance of the class declared in the task's `output` field in
`app.yaml`.

**Validates: Requirements 13.10, 20.6**

---

### Property 7: OCR threshold invariant

*For any* PDF page whose PyMuPDF `get_text()` output, after stripping leading and
trailing whitespace, contains fewer than 50 characters, the resulting `Page` SHALL have
`ocr_used` set to `True`; *for any* page whose stripped text is 50 or more characters,
`ocr_used` SHALL be `False` and `confidence` SHALL be `1.0`.

**Validates: Requirements 3.3, 3.6, 20.7**

---

### Property 8: Chunker word-count bounds

*For any* non-empty text input, every `Chunk` produced by the chunker SHALL contain
between 1 and 600 words inclusive.

**Validates: Requirements 7.1**

---

### Property 9: Cleaner paragraph preservation

*For any* text containing two or more consecutive newline characters, the cleaner output
SHALL normalise those runs to exactly two newline characters, and SHALL NOT introduce
any run of three or more newlines.

**Validates: Requirements 6.4**

---

### Property 10: `Document.to_text()` ordering

*For any* `Document` with pages in arbitrary order, `to_text()` SHALL produce a string
whose page texts appear in strictly ascending order of `page.number`, separated by
single newline characters.

**Validates: Requirements 1.4**

---

### Property 11: Citation suffix annotation

*For any* list of `Chunk` objects returned by `retrieve()`, every chunk's `.text` field
SHALL end with a suffix matching the pattern `[<doc_id>, page <N>]`, where `<doc_id>`
and `<N>` are sourced from the chunk's metadata, with `"unknown"` substituted for any
absent metadata value.

**Validates: Requirements 11.4**

---

## Error Handling

### Error Propagation Rules

| Situation | Error Raised | Caught By |
|---|---|---|
| PDF corrupt or unreadable | `DocumentLoadError` | API → HTTP 422; Engine sets status `"error"` |
| PDF OCR failure | `DocumentLoadError` | Same as above |
| DOCX/XLSX/CSV parse failure | `LoaderError` | Same as above |
| Chroma unavailable | `StoreError` | API → HTTP 503 |
| Unknown file extension + MIME type | `ValueError` | API → HTTP 422 |
| File path does not exist | `FileNotFoundError` | API → HTTP 404 |
| `complete_json` bad JSON after retry | `ValueError` | Logged; API → HTTP 500 |
| `python_check` raises `ValueError` | `ValueError` (re-raised) | API → HTTP 422 |
| Unknown `app` or `task` | `ValueError` | API → HTTP 404 |
| Unknown `doc_id` in `ask()` | `ValueError` | API → HTTP 404 |
| Bedrock/Ollama SDK failure | `RuntimeError` | API → HTTP 502 |

### Retry Logic

**`Engine.ask()`**: One retry when the LLM response contains no citation matching
`[<any string>, page <integer>]`. On second miss, returns `AnswerWithCitations` with
`answer="not found in document"` and `citations=[]`.

**`LLM_Client.complete_json()`**: One retry when the LLM response fails JSON parsing
or Pydantic validation. The retry prompt includes the original prompt, the bad response,
and the validation error message. Raises `ValueError` on second failure.

Both retry budgets are intentionally minimal to avoid runaway LLM costs.

### Pack Validation

The Pack Loader raises `ValueError` on the first validation error it encounters and
terminates startup. This is a fail-fast policy: a misconfigured pack is a code defect
that must be fixed before the server starts.

---

## Testing Strategy

### Framework and Libraries

- **pytest** for all tests
- **hypothesis** for property-based tests (minimum 100 iterations per property,
  configured via `@settings(max_examples=100)`)
- **pytest-mock** / `unittest.mock` for mocking external services (Bedrock, Ollama,
  Chroma)

### Test File Layout

```
tests/
  unit/
    test_models.py
    test_registry.py
    test_loaders/
      test_pdf.py
      test_docx.py
      test_excel.py
    test_processing/
      test_cleaner.py
      test_chunker.py
      test_embedder.py
    test_store/
      test_chroma_store.py
    test_rag/
      test_retriever.py
    test_llm/
      test_client.py
    test_packs.py
    test_engine.py
  property/
    test_models_props.py          # Properties 1, 3, 5, 10
    test_ingestion_props.py       # Properties 2, 7
    test_chunker_props.py         # Property 8
    test_cleaner_props.py         # Property 9
    test_retriever_props.py       # Properties 4, 11
    test_llm_props.py             # Property 5
    test_engine_props.py          # Properties 1, 2, 6
  integration/
    test_phase1_gate.py
    test_phase2_gate.py
    test_phase3_gate.py
    test_phase4_gate.py
  smoke/
    # auto-generated by hooks
    test_legal_smoke.py
    test_academic_smoke.py
```

### Unit Tests

Unit tests cover specific scenarios, edge cases, and error conditions with concrete
inputs. They complement property tests by testing named boundaries:

- Zero-page DOCX (falls back to one Page)
- CSV with no data rows (column-only page text)
- `complete_json` on first valid response (no retry triggered)
- `complete_json` on first-invalid/second-valid (one retry)
- `complete_json` on both-invalid (ValueError raised)
- `load_any` with `.PDF` extension (uppercase normalised)
- `load_any` with unrecognised extension + PDF MIME type (MIME fallback)
- `Cleaner` on empty string (returns empty string)
- `Chunker` on whitespace-only input (returns empty list)

### Property Tests

Each property test maps directly to a named Correctness Property in this document.
Every test is tagged with a comment referencing its design property.

**Tag format**: `# Feature: engine, Property <N>: <property_text>`

```python
# Example property test skeleton
from hypothesis import given, settings
from hypothesis import strategies as st

@settings(max_examples=100)
@given(raw=st.binary(min_size=1, max_size=10 * 1024 * 1024))
def test_sha256_identity(raw: bytes) -> None:
    # Feature: engine, Property 1: SHA-256 identity
    import hashlib
    expected_id = hashlib.sha256(raw).hexdigest()
    doc = Document(
        id=expected_id,
        filename="test.pdf",
        doc_type=DocType.pdf,
        pages=[Page(number=1, text="x", ocr_used=False, confidence=1.0)],
        metadata={},
    )
    assert doc.id == expected_id
```

**Property → test file mapping:**

| Property | Test File | Key Strategy |
|---|---|---|
| 1: SHA-256 identity | `test_models_props.py` | `st.binary(min_size=1)` |
| 2: Ingestion idempotency | `test_ingestion_props.py` | `st.binary()` + mocked pipeline |
| 3: Chunk metadata completeness | `test_models_props.py` | `st.builds(Chunk, ...)` |
| 4: Retrieval filter isolation | `test_retriever_props.py` | Multiple doc_ids, random queries |
| 5: complete_json round-trip | `test_llm_props.py` | `st.builds(schema_class, ...)` |
| 6: run_task type correctness | `test_engine_props.py` | Mocked pack + LLM |
| 7: OCR threshold invariant | `test_ingestion_props.py` | `st.text()` around 50-char boundary |
| 8: Chunker word-count bounds | `test_chunker_props.py` | `st.text(min_size=1)` |
| 9: Cleaner paragraph preservation | `test_cleaner_props.py` | `st.text()` with embedded newlines |
| 10: `to_text()` ordering | `test_models_props.py` | `st.lists(st.builds(Page, ...))` |
| 11: Citation suffix annotation | `test_retriever_props.py` | `st.builds(Chunk, ...)` |

### Integration Tests (Phase Gates)

**Phase 1 Gate** (`test_phase1_gate.py`):
- Scanned PDF (< 50 chars per page): OCR invoked at 300 dpi with `fra+eng`; each page
  text ≥ 1 character.
- Text-native PDF (≥ 50 chars per page): OCR not invoked; each page text ≥ 50 chars.

**Phase 2 Gate** (`test_phase2_gate.py`):
- Upload PDF contract via `POST /documents/upload`, run Legal `clauses` task; every
  clause item has `source_page` as an integer > 0.

**Phase 3 Gate** (`test_phase3_gate.py`):
- Legal tasks (`clauses`, `missing_clauses`, `ask`) and Academic tasks (`summary`,
  `quiz`, `quiz_check`) each return schema-valid JSON via FastAPI route, MCP tool, and
  Gradio UI.

**Phase 4 Gate** (`test_phase4_gate.py`):
- All four file formats (PDF, DOCX, XLSX, CSV) ingest without error; each produces ≥ 1
  retrievable chunk.
- Every task across all App Packs returns schema-valid JSON with ≥ 1 `source_page`
  citation.

### Smoke Tests

Auto-generated by the `.kiro/hooks/` automation on every `apps/*/app.yaml` save.
One smoke test per task: ingest a sample document, run the task, assert the response
conforms to the declared Pydantic output schema.

### Phased Delivery Summary

| Phase | Deliverables | Gate Test |
|---|---|---|
| 1 | `core/models.py`, `core/registry.py`, `core/loaders/pdf.py`, `core/loaders/docx.py`, `pyproject.toml` | Scanned + text-native PDF ingest |
| 2 | `core/processing/`, `core/store/`, `core/rag/`, `core/llm/`, `core/engine.py`, `core/packs.py`, `api/main.py`, `apps/legal/` | PDF → Legal `clauses` with citations via API |
| 3 | `core/loaders/excel.py`, remaining Legal tasks, `apps/academic/`, `mcp_server.py`, `ui_gradio.py`, `.kiro/hooks/` | Both packs via API + MCP + Gradio |
| 4 | Integration tests all formats, `README.md`, `.env.example`, `LICENSE`, `data/samples/` | Fresh-clone demo |
