# Requirements Document

## Introduction

The DocBones engine is the domain-agnostic skeleton that powers every document-intelligence
application built on the platform. It covers everything in `core/` (data models, loaders,
processing, vector store, retriever, LLM client, main engine), plus the API layer
(`api/main.py`), the MCP server (`mcp_server.py`), the Gradio UI (`ui_gradio.py`), and the
automation hooks (`.kiro/hooks/`).

App Packs (`apps/*/`) are discovered and wired automatically at startup — adding a new pack
requires zero changes to engine code. The engine must never contain domain logic; all
domain knowledge lives exclusively in App Packs.

Delivery is split into four gated phases, each with an explicit integration gate that must
pass before the next phase begins.

---

## Glossary

- **Engine**: The domain-agnostic Python core that ingests documents, indexes them, and
  dispatches tasks to App Packs. Lives in `core/` and the top-level wiring files.
- **App Pack**: A self-contained folder (`apps/<name>/`) containing `app.yaml`,
  `schemas.py`, and `prompts/*.md`. Teaches the engine a new document-intelligence task.
- **Document**: A Pydantic v2 model representing an ingested file. Its `id` is the SHA-256
  hex digest of the raw file bytes.
- **Page**: A Pydantic v2 model representing one page of a Document, with text, OCR flag,
  and confidence score.
- **Chunk**: A Pydantic v2 model representing a text segment produced by the chunker.
  Carries `doc_id`, `page`, and `doc_type` in its metadata.
- **Loader**: A class that reads a file from disk and returns a Document.
- **Cleaner**: A processing step that normalises raw page text before chunking.
- **Chunker**: A processing step that splits cleaned text into Chunks.
- **Embedder**: A processing step that produces vector embeddings for Chunks.
- **VectorStore**: The abstract interface for storing and searching embedded Chunks.
- **ChromaStore**: The concrete VectorStore implementation backed by Chroma.
- **Retriever**: The component that queries the VectorStore and applies MMR re-ranking.
- **LLM_Client**: The module at `core/llm/client.py` through which all LLM calls are made.
- **Pack_Loader**: The startup component (`core/packs.py`) that discovers, validates, and
  wires App Packs.
- **API**: The FastAPI application at `api/main.py`.
- **MCP_Server**: The FastMCP server at `mcp_server.py`.
- **Gradio_UI**: The Gradio application at `ui_gradio.py`.
- **Citation**: A reference pairing a `doc_id` with a page number.
- **Task**: A named operation declared in an App Pack's `app.yaml`.
- **OCR**: Optical character recognition performed by pytesseract.
- **MMR**: Maximal Marginal Relevance — a re-ranking algorithm that balances relevance and
  diversity in retrieved results.
- **Bedrock**: Amazon Bedrock (Claude) — the default LLM backend.
- **Ollama**: The fallback LLM backend, selected by environment variable.
- **Ingestion_Cache**: The deduplication mechanism that skips re-processing a file whose
  SHA-256 is already present in the VectorStore.
- **python_check**: An optional deterministic validation function defined in an App Pack's
  `schemas.py` that is called after `complete_json` to enforce domain constraints.
- **smoke_test**: A minimal automated test that verifies an App Pack can ingest a sample
  document and return a valid response for each of its tasks.
- **StoreError**: An exception raised by ChromaStore when the Chroma collection cannot be
  read from or written to.
- **LoaderError**: An exception raised by a Loader when a file cannot be opened or parsed.
- **DocumentLoadError**: An exception raised by the PDF Loader when a file is corrupt or
  OCR fails.

---

## Requirements

### Requirement 1: Data Models

**User Story:** As an engine developer, I want a set of typed, validated data models for
documents, pages, chunks, answers, and citations, so that every component in the engine
exchanges strongly-typed objects with no raw dicts.

#### Acceptance Criteria

1. THE Engine SHALL define a `Document` Pydantic v2 model with fields: `id` (str, SHA-256
   hex digest of raw file bytes), `filename` (str, 1–255 characters), `doc_type` (enum),
   `pages` (`list[Page]`, 1–10,000 items), and `metadata` (`dict[str, str]`).
2. THE Engine SHALL define a `Page` Pydantic v2 model with fields: `number` (int, 1-based,
   minimum 1), `text` (str, 0–1,000,000 characters), `ocr_used` (bool), and `confidence`
   (float in the range 0.0–1.0 inclusive).
3. THE Engine SHALL define a `Chunk` Pydantic v2 model with fields: `id` (UUID str),
   `doc_id` (str), `page` (int, minimum 1), `text` (str, 1–10,000 characters), and
   `metadata` (`dict[str, str]`).
4. THE `Document` model SHALL provide a `to_text() -> str` method that concatenates the
   text of all pages sorted ascending by `page.number`, with pages separated by a newline
   character.
5. THE Engine SHALL define a `Citation` Pydantic v2 model with fields: `doc_id` (str) and
   `page` (int, minimum 1).
6. THE Engine SHALL define an `AnswerWithCitations` Pydantic v2 model with fields:
   `answer` (str, 1–100,000 characters) and `citations` (`list[Citation]`, 0–1,000 items).
7. THE Engine SHALL define a `DocType` enum with at least the values `pdf`, `docx`,
   `xlsx`, and `csv`.
8. WHEN a `Document` instance is created, THE Engine SHALL validate that the `id` field
   equals the lowercase SHA-256 hex digest (64 hexadecimal characters) of the raw bytes of
   the source file, and IF the value does not match that format, THEN THE Engine SHALL
   raise a `ValueError` indicating the field is invalid.
9. FOR ALL `Chunk` instances, the `metadata` dict SHALL contain the keys `doc_id`, `page`,
   and `doc_type`, each mapped to a non-`None` value, and IF any of those keys is absent
   or maps to `None`, THEN THE Engine SHALL raise a `ValueError` indicating which key is
   missing or null.
10. IF a `Page` has `ocr_used` set to `False`, THEN THE Engine SHALL set `confidence` to
    `1.0`.

---

### Requirement 2: Loader Registry

**User Story:** As an engine developer, I want a loader registry with a decorator-based
registration pattern and an auto-selecting dispatch function, so that adding a new file
format requires only writing a new loader class — no changes to dispatch logic.

#### Acceptance Criteria

1. THE Engine SHALL define an abstract `BaseLoader` class with an `extensions: list[str]`
   class attribute and an abstract `load(path: Path) -> Document` method, where
   `extensions` contains at least one non-empty string and each entry begins with a
   leading dot (e.g. `.pdf`).
2. THE Engine SHALL provide a `@register_loader` decorator that registers a `BaseLoader`
   subclass for each extension listed in its `extensions` attribute, where each extension
   key is normalized to lowercase before storage.
3. IF a `@register_loader` decorator is applied to a class whose `extensions` list
   contains an extension already registered by a different class, THEN THE Engine SHALL
   raise a `ValueError` identifying the conflicting extension and the previously registered
   loader class.
4. WHEN `load_any(path: Path)` is called, THE Engine SHALL normalize the file's extension
   to lowercase and select the matching registered loader.
5. IF no registered loader matches the file's lowercase extension, THEN THE Engine SHALL
   inspect the file's MIME type using the file's content (not solely its name) and select
   the loader whose registered extensions include a canonical extension for that MIME type.
6. IF no loader matches either the lowercase extension or the detected MIME type, THEN THE
   Engine SHALL raise a `ValueError` whose message includes the unrecognized extension and
   the detected MIME type.
7. IF `load_any` is called with a `path` that does not refer to an existing file, THEN THE
   Engine SHALL raise a `FileNotFoundError` before attempting loader selection.
8. THE Engine SHALL register the PDF loader for `.pdf`, the DOCX loader for `.docx`, the
   XLSX loader for `.xlsx`, and the CSV loader for `.csv` at import time, so that all four
   loaders are available without any additional caller setup.

---

### Requirement 3: PDF Loader

**User Story:** As a user, I want to ingest both text-based and scanned PDF files, so that
the engine can index any PDF regardless of whether it was digitally produced or scanned.

#### Acceptance Criteria

1. WHEN a PDF file is loaded, THE PDF_Loader SHALL extract text from each page using
   PyMuPDF and produce exactly one `Page` object per PDF page, with `number` set to the
   1-based index of that page.
2. IF a PDF file cannot be opened or is corrupt, THEN THE PDF_Loader SHALL raise a
   `DocumentLoadError` with an error message indicating the file path and reason for
   failure, and SHALL NOT produce any `Page` objects.
3. WHEN a page extracted from a PDF contains fewer than 50 characters of text after
   stripping leading and trailing whitespace, THE PDF_Loader SHALL render that page at
   300 dpi and pass the rendered image to pytesseract with languages `fra+eng`.
4. IF pytesseract fails to process a rendered page image, THEN THE PDF_Loader SHALL raise
   a `DocumentLoadError` with an error message indicating the page number and the OCR
   failure reason.
5. WHEN OCR is performed on a page, THE PDF_Loader SHALL set `ocr_used = True` and store
   the pytesseract confidence score, normalised to the range 0.0–1.0, in `Page.confidence`.
6. WHEN a page extracted from a PDF contains 50 or more characters (after stripping
   leading and trailing whitespace), THE PDF_Loader SHALL set `ocr_used = False` and
   `confidence = 1.0`.
7. THE PDF_Loader SHALL set the `Document.doc_type` field to `DocType.pdf`.

---

### Requirement 4: DOCX Loader

**User Story:** As a user, I want to ingest Word documents, so that contracts, reports, and
other DOCX files can be analysed alongside PDFs.

#### Acceptance Criteria

1. WHEN a DOCX file is loaded, THE DOCX_Loader SHALL extract paragraph text using
   python-docx and produce one `Page` object per logical page boundary, where a logical
   page boundary is defined by the presence of a `w:lastRenderedPageBreak` element or an
   explicit page-break paragraph in the DOCX XML; if no such boundary exists, THE
   DOCX_Loader SHALL produce exactly one `Page` object containing all extracted text.
2. WHEN a paragraph has a heading style, THE DOCX_Loader SHALL record the heading level
   as an integer (1–9, matching the numeric suffix of the Word heading style name) in the
   `Page.metadata` dict under the key `heading_level`.
3. WHEN a DOCX file contains tables, THE DOCX_Loader SHALL extract each table's contents
   as plain text by joining cell text with a tab character between cells and a newline
   character between rows, and include the resulting text in the `Page` object that
   contains the table's position in document order.
4. THE DOCX_Loader SHALL set `ocr_used = False` and `confidence = 1.0` for every `Page`
   object produced.
5. THE DOCX_Loader SHALL set the `Document.doc_type` field to `DocType.docx`.
6. IF a DOCX file cannot be opened or parsed by python-docx, THEN THE DOCX_Loader SHALL
   raise a `LoaderError` with an error message indicating the file path and the reason for
   failure, and SHALL NOT return a partial `Document`.

---

### Requirement 5: XLSX and CSV Loader

**User Story:** As a user, I want to ingest spreadsheets and CSV files, so that tabular
data can be queried and summarised alongside document formats.

#### Acceptance Criteria

1. WHEN an XLSX file is loaded, THE XLSX_Loader SHALL use pandas and openpyxl to read each
   sheet and produce one `Page` per sheet, where each `Page` carries the sheet name as its
   page label and a 1-based page number reflecting its position in the workbook.
2. WHEN a CSV file is loaded, THE CSV_Loader SHALL treat the entire file as a single sheet
   and produce exactly one `Page` with page number 1.
3. WHEN a sheet contains at least one row, THE Loader SHALL compose the page text from:
   (a) a header row listing every column name, (b) up to the first 5 data rows in tabular
   form, and (c) for each numeric column, the minimum, maximum, and mean values rounded to
   2 decimal places.
4. WHEN a sheet contains no data rows, THE Loader SHALL produce a `Page` whose text
   contains only the column names, with an empty statistics section.
5. IF an XLSX file cannot be opened or a sheet cannot be parsed, THEN THE XLSX_Loader
   SHALL raise a `LoaderError` with a message indicating the file path and the name of the
   failing sheet, and SHALL NOT produce any `Page` for that file.
6. IF a CSV file cannot be opened or parsed, THEN THE CSV_Loader SHALL raise a
   `LoaderError` with a message indicating the file path, and SHALL NOT produce any `Page`.
7. THE XLSX_Loader SHALL set the `Document.doc_type` field to `DocType.xlsx`.
8. THE CSV_Loader SHALL set the `Document.doc_type` field to `DocType.csv`.
9. THE Loader SHALL set `ocr_used = False` and `confidence = 1.0` for every `Page`
   produced.

---

### Requirement 6: Text Cleaner

**User Story:** As an engine developer, I want a text cleaning step that normalises raw
page text before chunking, so that headers, footers, and whitespace artefacts do not
pollute chunk boundaries or embeddings.

#### Acceptance Criteria

1. WHEN page text is cleaned, THE Cleaner SHALL detect and strip repeated header or footer
   lines that appear on three or more consecutive pages, where a header line is defined as
   the first non-empty line of a page and a footer line is defined as the last non-empty
   line of a page, and matching is case-sensitive exact string comparison after leading and
   trailing whitespace is trimmed.
2. WHEN page text is cleaned, THE Cleaner SHALL normalise all runs of whitespace
   (spaces, tabs, non-breaking spaces U+00A0, and carriage returns) to a single ASCII
   space (U+0020) per run.
3. WHEN page text is cleaned, THE Cleaner SHALL join soft-hyphenated line breaks — a word
   ending in a soft hyphen (U+00AD) or a hard hyphen (U+002D) followed immediately by a
   newline (U+000A) — into the unsplit word by removing the hyphen and newline characters,
   except when the hyphen is a hard hyphen (U+002D) and the resulting joined token appears
   in a dictionary of known hyphenated compound words supplied at construction time; if no
   dictionary is supplied, hard hyphens before a newline are always joined.
4. THE Cleaner SHALL preserve paragraph boundaries, defined as two or more consecutive
   newline characters (U+000A), by collapsing them to exactly two newline characters after
   all other cleaning steps are applied.
5. IF the input page text is an empty string or contains only whitespace characters, THEN
   THE Cleaner SHALL return an empty string without raising an error.
6. WHEN page text is cleaned, THE Cleaner SHALL apply cleaning steps in the following
   fixed order: (1) header/footer stripping, (2) soft-hyphen joining, (3) whitespace
   normalisation, (4) paragraph boundary preservation.

---

### Requirement 7: Chunker

**User Story:** As an engine developer, I want a chunker that splits cleaned text into
semantically coherent chunks with controlled overlap, so that retrieval operates on
well-bounded, context-rich segments.

#### Acceptance Criteria

1. WHEN text is chunked, THE Chunker SHALL produce chunks where each chunk contains at
   most 600 words, and no fewer than 1 word, using recursive character-based splitting.
2. WHEN text is chunked, THE Chunker SHALL apply an overlap of 100 words between
   consecutive chunks from the same page.
3. WHEN a line matching the pattern `^#{1,6}\s+\S` (ATX Markdown heading) or a line whose
   entire content is underlined with `=` or `-` characters (Setext heading style) is
   encountered, THE Chunker SHALL start a new chunk at that heading line, even if the
   current chunk has not yet reached 600 words.
4. WHEN a chunk is produced, THE Chunker SHALL assign a UUID as the chunk's `id`.
5. WHEN a chunk is produced, THE Chunker SHALL set the chunk's `doc_id` and `page` fields
   to match the source page.
6. IF the input text is empty or contains only whitespace, THEN THE Chunker SHALL return
   an empty list without raising an error.

---

### Requirement 8: Embedder

**User Story:** As an engine developer, I want an embedder that attaches vector
representations and metadata to every chunk, so that the vector store can support
semantic retrieval filtered by document or document type.

#### Acceptance Criteria

1. WHEN chunks are submitted for embedding, THE Embedder SHALL use the
   `intfloat/multilingual-e5-base` model via sentence-transformers to produce exactly one
   embedding vector per chunk, where the vector dimensionality matches the model's output
   dimension of 768 floats.
2. WHEN an embedding is produced, THE Embedder SHALL attach a metadata dict to the chunk
   containing at minimum the keys `doc_id`, `page`, and `doc_type`, where `doc_id` is a
   non-empty string, `page` is a non-negative integer, and `doc_type` is one of the
   `DocType` enum values.
3. THE Embedder SHALL load the sentence-transformers model once per process and reuse it
   for all subsequent embedding calls, such that a second embedding call within the same
   process does not trigger a second model load.
4. IF the sentence-transformers model cannot be loaded at startup, THEN THE Embedder SHALL
   raise an error indicating the model failed to load before accepting any embedding
   request.
5. IF a chunk submitted for embedding has an empty or whitespace-only text body, THEN THE
   Embedder SHALL raise an error indicating the chunk text is invalid and no embedding
   shall be produced for that chunk.

---

### Requirement 9: Ingestion Cache

**User Story:** As a user, I want duplicate file ingestion to be skipped automatically,
so that uploading the same file twice does not create redundant chunks or waste compute.

#### Acceptance Criteria

1. WHEN `ingest(path)` is called, THE Engine SHALL compute the SHA-256 hex digest of the
   file's raw bytes and check whether a Document with that `id` already exists in the
   VectorStore.
2. IF a Document with the computed `id` already exists in the VectorStore, THEN THE Engine
   SHALL return the existing `doc_id` immediately without loading, cleaning, chunking, or
   embedding the file.
3. IF no Document with the computed `id` exists in the VectorStore, THEN THE Engine SHALL
   proceed with the full load → clean → chunk → embed → store pipeline and return the
   newly assigned `doc_id`.
4. FOR ALL invocations of `ingest(path)` with the same file bytes, THE Engine SHALL return
   the same `doc_id` value.
5. FOR ALL invocations of `ingest(path)` with the same file bytes, THE VectorStore SHALL
   contain exactly one set of chunks for that `doc_id` after any number of ingestion calls.
6. IF the file at `path` does not exist or cannot be read when `ingest(path)` is called,
   THEN THE Engine SHALL raise a `FileNotFoundError` indicating the file is inaccessible
   without modifying the VectorStore.
7. IF the VectorStore is unavailable when the existence check is performed, THEN THE Engine
   SHALL raise a `StoreError` indicating the store is unreachable and SHALL NOT proceed
   with loading or embedding the file.

---

### Requirement 10: Vector Store Interface and ChromaStore

**User Story:** As an engine developer, I want a stable abstract interface for the vector
store so that the rest of the engine is decoupled from Chroma, and I want a single
concrete implementation so that embeddings are persisted and searchable.

#### Acceptance Criteria

1. THE Engine SHALL define an abstract `VectorStore` class in `core/store/` with the
   methods: `add(chunks: list[Chunk]) -> None`, `search(query: str, k: int, filter:
   dict | None) -> list[Chunk]`, `exists(doc_id: str) -> bool`, and `delete(doc_id: str)
   -> None`.
2. THE Engine SHALL provide a `ChromaStore` class in `core/store/chroma_store.py` that
   implements `VectorStore` using the Chroma library.
3. THE Engine SHALL ensure that no module outside `core/store/chroma_store.py` imports
   the Chroma library directly.
4. WHEN `add(chunks)` is called, THE ChromaStore SHALL persist all chunks to the Chroma
   collection, where each chunk is stored with its text content, its embedding vector
   generated by `intfloat/multilingual-e5-base`, and its metadata (at minimum `doc_id`
   and `page` fields).
5. WHEN `add(chunks)` is called with a list containing a chunk whose `doc_id` already
   exists in the collection, THE ChromaStore SHALL overwrite the existing chunk entries
   for that `doc_id` with the new chunks.
6. WHEN `add(chunks)` is called with an empty list, THE ChromaStore SHALL return without
   error and leave the collection unchanged.
7. WHEN `search(query, k, filter)` is called, THE ChromaStore SHALL return at most `k`
   `Chunk` objects ranked by descending cosine similarity between their stored embedding
   and the embedding of `query`, where `k` is an integer in the range 1 to 50 inclusive.
8. IF `filter` is provided in a `search` call and no chunks match both the filter and the
   similarity ranking, THEN THE ChromaStore SHALL return an empty list.
9. WHEN `exists(doc_id)` is called, THE ChromaStore SHALL return `True` if and only if at
   least one chunk with the given `doc_id` is present in the collection, and `False`
   otherwise.
10. WHEN `delete(doc_id)` is called, THE ChromaStore SHALL remove all chunks with the
    given `doc_id` from the collection, leaving all chunks belonging to other `doc_id`
    values unchanged.
11. IF `delete(doc_id)` is called with a `doc_id` that does not exist in the collection,
    THEN THE ChromaStore SHALL return without error and leave the collection unchanged.
12. IF the Chroma collection cannot be read from or written to during any `VectorStore`
    operation, THEN THE ChromaStore SHALL raise a `StoreError` with a message indicating
    which operation failed and the underlying cause.

---

### Requirement 11: Retriever

**User Story:** As an engine developer, I want a retriever that uses top-k search followed
by MMR re-ranking, so that retrieved chunks are both relevant and diverse, and each chunk
is annotated with its source for citation purposes.

#### Acceptance Criteria

1. WHEN `retrieve(query, k, filter)` is called, THE Retriever SHALL query the VectorStore
   with the given `query`, `k`, and `filter` arguments, where `k` is an integer in the
   range 1 to 50 inclusive.
2. WHEN results are returned from the VectorStore, THE Retriever SHALL fetch an initial
   candidate set of `min(k * 4, total_available)` chunks and apply Maximal Marginal
   Relevance re-ranking to that candidate set, returning the top `k` chunks from the
   re-ranked results.
3. IF the VectorStore returns fewer than `k` chunks for the given query and filter, THEN
   THE Retriever SHALL return all available chunks without error, annotated as specified
   in criterion 4.
4. WHEN a chunk is returned by `retrieve()`, THE Retriever SHALL append a suffix of the
   form `[doc_id, page N]` to the chunk's text, using the chunk's `doc_id` and `page`
   metadata fields; IF either metadata field is absent, THEN THE Retriever SHALL use the
   literal string `"unknown"` in place of the missing value.
5. WHEN a `filter` argument is provided to `retrieve()`, THE Retriever SHALL pass it
   unchanged to the VectorStore's `search` method.

---

### Requirement 12: LLM Client

**User Story:** As an engine developer, I want a single LLM client module that abstracts
Bedrock and Ollama behind a stable interface, so that no other module ever calls an LLM
API directly.

#### Acceptance Criteria

1. THE LLM_Client SHALL expose a `complete(prompt: str) -> str` function that returns a
   plain-text completion from the active LLM backend.
2. THE LLM_Client SHALL expose a `complete_json(prompt: str, schema: type[BaseModel]) ->
   BaseModel` function that requests a JSON completion and validates the response against
   the provided Pydantic v2 schema.
3. WHEN `complete_json` is called and the LLM response is not valid JSON or fails Pydantic
   validation against the provided schema, THE LLM_Client SHALL send a correction prompt
   to the LLM that includes the validation error details and retry the request exactly once.
4. IF the retry response from the LLM also fails Pydantic validation, THEN THE LLM_Client
   SHALL raise a `ValueError` containing the validation error.
5. THE LLM_Client SHALL use Amazon Bedrock (Claude) as the default backend, with the model
   id read from an environment variable.
6. IF the environment variable that selects the Ollama backend is set at process startup,
   THEN THE LLM_Client SHALL route all calls to the Ollama backend instead of Bedrock.
7. THE LLM_Client SHALL read all credentials and model identifiers exclusively from
   environment variables; no credentials or model ids shall appear in source code.
8. THE Engine SHALL ensure that no module outside `core/llm/client.py` calls a Bedrock or
   Ollama API directly.
9. FOR ALL responses from `complete_json`, the returned model SHALL pass
   `model.model_validate(model.model_dump())` without raising a validation error.
10. IF the underlying LLM backend raises an exception during a `complete` or `complete_json`
    call (such as a network error, authentication failure, or SDK-level error), THEN THE
    LLM_Client SHALL propagate the exception to the caller as a `RuntimeError` with a
    message indicating the backend that failed and the original error detail, without
    performing a retry.

---

### Requirement 13: Engine Orchestration

**User Story:** As a developer building on DocBones, I want a single engine entry point
that coordinates ingestion and querying so that callers never need to orchestrate loaders,
chunkers, or the LLM themselves.

#### Acceptance Criteria

1. THE Engine SHALL expose an `ingest(path: Path) -> str` function that executes the
   pipeline: load → clean → chunk → embed → store, and returns the `doc_id`.
2. WHEN `ingest(path)` determines the document is already indexed (see Requirement 9),
   THE Engine SHALL return the existing `doc_id` without executing any pipeline step.
3. THE Engine SHALL expose an `ask(doc_id: str, question: str) -> AnswerWithCitations`
   function that retrieves relevant chunks, calls the LLM, and returns an
   `AnswerWithCitations`.
4. WHEN the LLM response from `ask()` contains no citation matching the pattern
   `[<any string>, page <integer>]`, THE Engine SHALL retry the LLM call once.
5. IF the retry response also contains no citation matching the pattern
   `[<any string>, page <integer>]`, THEN THE Engine SHALL return an
   `AnswerWithCitations` whose `answer` field is `"not found in document"` and whose
   `citations` list is empty.
6. WHEN `ask()` is called with a `doc_id` that does not exist in the vector store,
   THE Engine SHALL raise a `ValueError` indicating the document was not found.
7. WHEN `run_task(app: str, task: str, doc_id: str, question: str | None) -> BaseModel`
   is called, THE Engine SHALL retrieve chunks using the task's retrieval config, render
   the task's prompt template substituting an empty string for `{question}` when
   `question` is `None`, call `complete_json`, run the optional `python_check`, and
   return the validated output model.
8. WHEN `run_task()` is called and the App Pack task defines a `python_check` function,
   THE Engine SHALL call that function with the validated model.
9. IF the `python_check` function raises a `ValueError`, THEN THE Engine SHALL propagate
   that `ValueError` unchanged to the caller.
10. FOR ALL `run_task()` calls, the returned model SHALL be an instance of the class named
    in the task's `output` field in `app.yaml`.
11. IF `run_task()` is called with an `app` or `task` name that is not registered,
    THEN THE Engine SHALL raise a `ValueError` indicating which name was not found.

---

### Requirement 14: Pack Loader

**User Story:** As a developer, I want the engine to discover and wire all App Packs
automatically at startup so that adding a new costume requires no engine code changes.

#### Acceptance Criteria

1. WHEN the server starts, THE Pack_Loader SHALL scan all directories matching
   `apps/*/app.yaml`.
2. WHEN an `app.yaml` is found, THE Pack_Loader SHALL validate that all required fields
   (`name`, `display_name`, `description`, `tasks`) are present; IF any required field is
   absent, THE Pack_Loader SHALL raise a `ValueError` naming the missing field and the
   `app.yaml` path.
3. WHEN an `app.yaml` is found, THE Pack_Loader SHALL validate that the `name` field
   matches the directory name exactly; IF they differ, THE Pack_Loader SHALL raise a
   `ValueError` identifying both values.
4. WHEN an `app.yaml` references a prompt file, THE Pack_Loader SHALL verify that the file
   exists at the declared path relative to the pack directory; IF it does not exist, THE
   Pack_Loader SHALL raise a `ValueError` naming the missing file path.
5. WHEN an `app.yaml` references a schema class in its `output` field, THE Pack_Loader
   SHALL verify that the class is importable from the pack's `schemas.py`; IF it is not,
   THE Pack_Loader SHALL raise a `ValueError` naming the missing class and the pack it
   belongs to.
6. WHEN an `app.yaml` defines a task with a `python_check` field, THE Pack_Loader SHALL
   verify that the named function is importable from the pack's `schemas.py`; IF it is not,
   THE Pack_Loader SHALL raise a `ValueError` naming the missing function and the task.
7. WHEN an `app.yaml` defines a task with a `retrieval.k` value, THE Pack_Loader SHALL
   validate that the value is an integer in the range 1 to 50 inclusive; IF it is not, THE
   Pack_Loader SHALL raise a `ValueError` naming the task and the invalid value.
8. FOR EACH valid task in a valid App Pack, THE Pack_Loader SHALL register a FastAPI route
   at `POST /{name}/{doc_id}/{task_id}`, where `{name}` and `{task_id}` are taken from
   `app.yaml`.
9. FOR EACH valid task in a valid App Pack, THE Pack_Loader SHALL register an MCP tool
   named `{name}_{task_id}` via FastMCP, where the tool description is set to the pack's
   `display_name` and task `id`.
10. FOR EACH valid App Pack, THE Pack_Loader SHALL register one Gradio tab entry labelled
    with the pack's `display_name`, containing one sub-element per task in the pack.
11. IF any App Pack fails validation, THEN THE Pack_Loader SHALL log an error message
    identifying the failing pack and the reason, and SHALL raise the `ValueError` to
    terminate startup; it SHALL NOT skip the invalid pack and continue.
12. THE Pack_Loader SHALL import each pack's `schemas.py` using Python's `importlib` at
    startup, before registering any routes, tools, or tabs for that pack.
13. WHEN the server starts and no directories matching `apps/*/app.yaml` are found, THE
    Pack_Loader SHALL log a warning indicating that no App Packs were discovered and SHALL
    complete startup without registering any routes, tools, or tabs.

---

### Requirement 15: HTTP API

**User Story:** As an API consumer, I want REST endpoints for uploading documents, checking
ingestion status, asking questions, and running App Pack tasks, so that any HTTP client can
interact with DocBones.

#### Acceptance Criteria

1. THE API SHALL expose `POST /documents/upload` accepting a multipart file upload with a
   maximum file size of 50 MB and file types limited to PDF, DOCX, XLSX, and CSV; it SHALL
   return a Pydantic v2 response body containing `doc_id` (str) and `status`
   (`"processing"`).
2. WHEN a file is uploaded to `POST /documents/upload`, THE API SHALL start ingestion as a
   background task so that the HTTP response is returned within 2 seconds of receiving the
   complete file payload.
3. IF a file uploaded to `POST /documents/upload` exceeds 50 MB or has an unsupported file
   type, THEN THE API SHALL return an HTTP 422 error response indicating the rejection
   reason without starting a background task.
4. THE API SHALL expose `GET /documents/{id}` returning a Pydantic v2 response body
   containing the Document metadata and an `ingestion_status` field whose value is one of
   `pending`, `ready`, or `error`.
5. IF `GET /documents/{id}` is called with an `id` that does not exist, THEN THE API SHALL
   return an HTTP 404 error response indicating the document was not found.
6. THE API SHALL expose `POST /documents/{id}/ask` accepting a Pydantic v2 request body
   `{question: str}` with `question` between 1 and 2000 characters, and returning a
   Pydantic v2 response body `{answer: str, citations: list[Citation]}`.
7. IF `POST /documents/{id}/ask` is called when the document's `ingestion_status` is
   `pending` or `error`, THEN THE API SHALL return an HTTP 409 error response indicating
   the document is not ready for querying.
8. THE API SHALL auto-register all App Pack task routes produced by the Pack_Loader under
   the pattern `POST /{pack_name}/{doc_id}/{task_id}`.
9. THE API SHALL provide OpenAPI documentation for all routes, with Pydantic v2 request and
   response models.
10. THE API SHALL be implemented with FastAPI.

---

### Requirement 16: MCP Server

**User Story:** As an AI agent developer, I want DocBones to expose its core operations
and all App Pack tasks as MCP tools, so that any MCP-compatible client can ingest
documents and run tasks without calling the HTTP API directly.

#### Acceptance Criteria

1. THE MCP_Server SHALL be implemented using FastMCP.
2. WHEN a caller invokes the `ingest` tool with a file path string of 1 to 4096 characters
   referencing a supported file type, THE MCP_Server SHALL process the file through the
   same ingestion pipeline used by the HTTP API and return a non-empty `doc_id` string.
3. IF the file path provided to the `ingest` tool does not exist, is not readable, or
   refers to an unsupported file type, THEN THE MCP_Server SHALL return an error response
   indicating the reason for failure without creating a partial index entry.
4. WHEN a caller invokes the `ask` tool with a `doc_id` string and a `question` string of
   1 to 2048 characters, THE MCP_Server SHALL return an `AnswerWithCitations` response
   containing an answer text and at least one citation with a `doc_id` and `page` number.
5. IF the `doc_id` provided to the `ask` tool does not correspond to any ingested document,
   THEN THE MCP_Server SHALL return an error response indicating the document was not
   found.
6. WHEN a caller invokes the `run_task` tool with a valid `app` name, `task` id, `doc_id`,
   and optional `question`, THE MCP_Server SHALL execute the named task through the same
   engine path used by the HTTP API and return a schema-validated response matching the
   App Pack's output model for that task.
7. IF the `app` or `task` arguments provided to `run_task` do not match any loaded App
   Pack task, THEN THE MCP_Server SHALL return an error response indicating which argument
   was unrecognized.
8. WHEN the Pack_Loader registers an App Pack task with id `{task}` under app `{app}`, THE
   MCP_Server SHALL expose an additional MCP tool named `{app}_{task}` whose description
   is sourced from the App Pack's `app.yaml` `display_name` and task `id` fields.
9. IF a `question` argument is omitted when invoking a tool for a task whose prompt
   template contains `{question}`, THEN THE MCP_Server SHALL substitute an empty string
   for `{question}` without returning an error.

---

### Requirement 17: Gradio UI

**User Story:** As a user without API knowledge, I want a browser-based UI for uploading
documents and running App Pack tasks, so that I can use DocBones without writing code.

#### Acceptance Criteria

1. THE Gradio_UI SHALL be implemented using Gradio with a dark purple and orange Halloween
   theme, where the primary background color is dark purple and interactive elements use
   orange as the accent color.
2. WHEN the Gradio_UI loads, THE Gradio_UI SHALL present a file upload area that accepts
   PDF, DOCX, XLSX, and CSV files up to 50 MB each and displays a visible label indicating
   accepted formats.
3. FOR EACH App Pack discovered at startup, THE Gradio_UI SHALL create one tab labelled
   with the pack's `display_name` and containing one sub-section per task defined in that
   pack.
4. WHEN a user submits a task, THE Gradio_UI SHALL display the result within 60 seconds or
   show an error message indicating that the request timed out.
5. IF a file upload fails, THEN THE Gradio_UI SHALL display an error message indicating
   the reason for failure and preserve the file selection state so the user can retry
   without re-selecting the file.
6. WHERE the Legal App Pack is active, THE Gradio_UI SHALL map risk level values to display
   labels: `"low"` → `"Safe 🕯️"`, `"medium"` → `"Haunted 👻"`, `"high"` → `"Deadly 💀"`.
7. THE Gradio_UI SHALL keep all API and JSON responses using the string values `low`,
   `medium`, and `high` for risk levels; the emoji mapping SHALL be applied only in the
   Gradio_UI layer.

---

### Requirement 18: Automation Hooks

**User Story:** As a developer working on App Packs, I want automated hooks that validate
and test my pack whenever I save or add files, so that mistakes are caught immediately
without running the test suite manually.

#### Acceptance Criteria

1. WHEN a file matching `apps/*/app.yaml` is saved, THE Hook SHALL validate the file
   against the App Pack contract, checking that all required fields (`name`,
   `display_name`, `description`, `tasks`) are present, that every `prompt` path
   referenced in `tasks` resolves to an existing file under `apps/<name>/prompts/`, and
   that every `output` class referenced in `tasks` is importable from that pack's
   `schemas.py`.
2. WHEN a file matching `apps/*/app.yaml` is saved and validation passes, THE Hook SHALL
   generate or overwrite a pytest file at `tests/smoke/test_<name>_smoke.py` containing
   one smoke test per task defined in that App Pack's `tasks` list.
3. WHEN a new file is created under `data/samples/`, THE Hook SHALL invoke the ingestion
   pipeline on that file and report either a success message stating the number of chunks
   indexed or an error message identifying the failure reason, within 60 seconds of file
   creation.
4. IF validation of an `apps/*/app.yaml` file fails, THEN THE Hook SHALL output an error
   message identifying the specific field name that is missing or invalid, or the path of
   the missing prompt file or unresolvable schema class, before exiting with a non-zero
   status code.
5. IF the ingestion smoke test triggered by a new file under `data/samples/` fails, THEN
   THE Hook SHALL output an error message identifying the failing file path and the step
   at which ingestion failed (file reading, parsing, chunking, or indexing).

---

### Requirement 19: Phased Delivery Gates

**User Story:** As a project stakeholder, I want delivery to progress through four gated
phases with explicit integration tests at each gate, so that the project is always in a
working, demonstrable state at every phase boundary.

#### Acceptance Criteria

1. WHEN Phase 1 is complete, THE Engine SHALL pass an integration test demonstrating that
   a scanned PDF file (at least one page containing fewer than 50 characters of
   extractable text after whitespace stripping) is ingested, OCR is invoked at 300 dpi
   with languages `fra+eng`, and the extracted text for each page contains at least 1
   character.
2. WHEN Phase 1 is complete, THE Engine SHALL pass an integration test demonstrating that
   a text-native PDF file is ingested and each page's extracted text contains at least 50
   characters without invoking the OCR path.
3. WHEN Phase 2 is complete, THE Engine SHALL pass an integration test demonstrating that
   a PDF contract is uploaded via the FastAPI endpoint and the Legal `clauses` task returns
   a response in which every clause item includes a `source_page` field with an integer
   value greater than zero.
4. WHEN Phase 3 is complete, THE Engine SHALL pass integration tests demonstrating that
   the Legal App Pack tasks (`clauses`, `missing_clauses`, `ask`) and the Academic App
   Pack tasks (`summary`, `quiz`, `quiz_check`) each return schema-valid JSON responses
   when invoked through the FastAPI route, the MCP tool, and the Gradio UI.
5. IF a Phase 3 integration test invokes an App Pack task through any of the three
   interfaces and the response does not conform to the task's declared Pydantic output
   schema, THEN THE Engine SHALL fail that test with an error message indicating the
   interface, task ID, and schema field that failed validation.
6. WHEN Phase 4 is complete, THE Engine SHALL pass integration tests confirming that each
   of the four file formats (PDF, DOCX, XLSX, CSV) is ingested without error and produces
   at least one retrievable chunk in the vector store.
7. WHEN Phase 4 is complete, THE Engine SHALL pass integration tests confirming that every
   task defined across all App Packs returns a schema-valid JSON response containing at
   least one `source_page` citation.
8. WHEN Phase 4 is complete, THE project repository SHALL contain a `README.md`, a
   `.env.example` listing every required environment variable, an `MIT LICENSE` file, and
   at least one sample document per supported file format (PDF, DOCX, XLSX, CSV) placed in
   `data/samples/`, such that a developer can run the full demo from a fresh clone by
   following only the README instructions.

---

### Requirement 20: Correctness Properties

**User Story:** As an engineer maintaining DocBones, I want a suite of property-based
tests covering the core invariants of the engine, so that regressions are caught
automatically regardless of the specific inputs used.

#### Acceptance Criteria

1. WHEN a property test generates a file of between 1 byte and 10 MB of arbitrary bytes,
   THE Engine SHALL produce a `Document` whose `id` equals the SHA-256 hex digest of those
   exact raw bytes.
2. WHEN a property test ingests the same raw bytes a second time, THE Engine SHALL return
   the same `doc_id` as the first ingestion and the total chunk count for that `doc_id` in
   the VectorStore SHALL equal the chunk count recorded after the first ingestion.
3. WHEN a property test generates a `Chunk` instance, THE Engine SHALL produce a
   `metadata` dict that contains the keys `doc_id`, `page`, and `doc_type`, each mapped to
   a non-`None` value.
4. WHEN a property test calls `retrieve()` with a `doc_id` filter value, THE Engine SHALL
   return only chunks whose `doc_id` metadata value is exactly equal to the filter value,
   with zero chunks returned that carry a different `doc_id`.
5. WHEN a property test calls `complete_json()` and it returns without raising an
   exception, THE Engine SHALL produce a model instance for which
   `model.model_validate(model.model_dump())` completes without raising a `ValidationError`.
6. WHEN a property test calls `run_task()` and the call returns without raising an
   exception, THE Engine SHALL return an object that is an instance of the class declared
   in the task's `output` field; IF `run_task()` raises an exception, THEN THE Engine
   SHALL propagate it unmodified so the test records a failure.
7. WHEN a property test supplies a PDF page whose PyMuPDF `get_text()` output, after
   stripping leading and trailing whitespace, contains fewer than 50 characters, THE Engine
   SHALL produce a `Page` object with `ocr_used` set to `True`.

---

### Requirement 21: Tech Stack Constraints

**User Story:** As a team member, I want the technology choices encoded in the requirements
so that every contributor uses the same libraries and patterns from the start.

#### Acceptance Criteria

1. THE Engine SHALL be implemented in Python 3.11 or later.
2. THE Engine SHALL use `uv` for dependency management and virtual environment creation.
3. THE Engine SHALL use `ruff` for all linting and formatting; no other formatting tools
   shall be used.
4. THE Engine SHALL use `pytest` for all tests, with test files mirroring the source tree
   under `tests/`.
5. THE Engine SHALL apply full type hints to every function and method signature; `Any`
   shall be used only as a last resort, meaning no alternative typed annotation exists.
6. THE Engine SHALL use Pydantic v2 for all data models, request bodies, and response
   schemas; `dict` shall not substitute for a typed model.
7. IF a module other than `core/store/chroma_store.py` imports Chroma directly, THEN THE
   Engine SHALL fail its test suite with an import-boundary violation.
8. IF a module other than `core/llm/client.py` calls a Bedrock or Ollama API directly,
   THEN THE Engine SHALL fail its test suite with an import-boundary violation.
9. THE Engine SHALL contain no domain logic; all domain knowledge SHALL reside exclusively
   in App Packs under `apps/`.
10. IF an App Pack under `apps/` contains fewer than the three required files (`app.yaml`,
    `schemas.py`, and at least one `prompts/<task_id>.md`), THEN THE Engine SHALL raise a
    configuration error at startup and refuse to register that App Pack.
