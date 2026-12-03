# Implementation Plan: DocBones Engine

## Overview

Delivery is split into four gated phases. Each phase ends with an integration gate test
that must pass before the next phase begins. Tasks within each phase are ordered so
every dependency comes before the task that needs it.

The language is Python 3.11+. Use `uv` for dependencies, `ruff` for linting, `pytest`
for all tests, and Pydantic v2 for every model.

---

## Tasks

### Phase 1 — Foundations

- [x] 1. Create project scaffolding and configuration
  - [x] 1.1 Write `pyproject.toml` with all dependencies
    - Declare `[project]` metadata and Python `>=3.11` constraint
    - Add runtime deps: `pymupdf`, `pytesseract`, `python-docx`, `pandas`, `openpyxl`,
      `sentence-transformers`, `chromadb`, `fastapi`, `uvicorn`, `fastmcp`, `gradio`,
      `pydantic>=2`, `boto3`, `httpx`, `pyyaml`
    - Add dev deps: `pytest`, `hypothesis`, `pytest-mock`, `ruff`
    - Configure `[tool.ruff]` with line-length 100 and standard rule sets
    - Configure `[tool.pytest.ini_options]` with `testpaths = ["tests"]`
    - _Requirements: 21.1, 21.2, 21.3, 21.4_

  - [x] 1.2 Write `.env.example`
    - List every required environment variable with placeholder values:
      `BEDROCK_MODEL_ID`, `LLM_BACKEND`, `OLLAMA_BASE_URL`, `OLLAMA_MODEL_ID`,
      `CHROMA_COLLECTION`, `CHROMA_PATH`, plus AWS credential vars
    - Add a one-line comment above each variable explaining its purpose
    - _Requirements: 19.8, 21.7, 21.8_

- [x] 2. Implement core data models
  - [x] 2.1 Write `core/models.py`
    - Define `DocType` enum: `pdf`, `docx`, `xlsx`, `csv`
    - Define `Page` Pydantic v2 model with `model_validator` that sets `confidence=1.0`
      when `ocr_used=False`
    - Define `Chunk` Pydantic v2 model with `model_validator` enforcing presence of
      `doc_id`, `page`, `doc_type` in metadata
    - Define `Document` Pydantic v2 model with `field_validator` checking 64-char
      lowercase hex SHA-256 format; implement `to_text()` method sorting pages ascending
    - Define `Citation` and `AnswerWithCitations` Pydantic v2 models
    - Define error hierarchy: `DocBonesError`, `DocumentLoadError`, `LoaderError`,
      `StoreError`
    - Docstrings on every class and public method
    - _Requirements: 1.1–1.10_

  - [ ]* 2.2 Write property tests for `core/models.py`
    - `tests/property/test_models_props.py`
    - **Property 1: SHA-256 identity** — `st.binary(min_size=1)`, assert `Document.id`
      equals `hashlib.sha256(raw).hexdigest()`
    - **Property 3: Chunk metadata completeness** — `st.builds(Chunk, ...)`, assert
      `metadata` contains `doc_id`, `page`, `doc_type` all non-None
    - **Property 10: `Document.to_text()` ordering** — `st.lists(st.builds(Page, ...),
      min_size=1)`, assert page texts appear in ascending `page.number` order
    - **Validates: Requirements 1.4, 1.8, 1.9, 20.1, 20.3**

  - [x] 2.3 Write unit tests for `core/models.py`
    - `tests/unit/test_models.py`
    - Test `Document` rejects non-hex, wrong-length, uppercase SHA-256 `id`
    - Test `Page` auto-sets `confidence=1.0` when `ocr_used=False`
    - Test `Chunk` raises `ValueError` for each missing/None metadata key
    - Test `Document.to_text()` with out-of-order pages and single page
    - _Requirements: 1.1–1.10_

- [x] 3. Implement loader registry
  - [x] 3.1 Write `core/registry.py`
    - Define abstract `BaseLoader` with `extensions: list[str]` and abstract
      `load(path: Path) -> Document`
    - Implement `@register_loader` decorator: normalise extensions to lowercase, raise
      `ValueError` on duplicate registration
    - Implement `load_any(path: Path)`: raise `FileNotFoundError` if path missing,
      normalise extension, fall back to MIME detection via `python-magic` or
      `mimetypes`+file content sniffing, raise `ValueError` if no loader matches
    - Docstrings on all public symbols
    - _Requirements: 2.1–2.8_

  - [x] 3.2 Write unit tests for `core/registry.py`
    - `tests/unit/test_registry.py`
    - Test `.PDF` extension (uppercase) normalised to `.pdf`
    - Test duplicate registration raises `ValueError` naming both classes
    - Test missing file raises `FileNotFoundError`
    - Test unrecognised extension + PDF MIME type triggers MIME fallback
    - Test unrecognised extension + unrecognised MIME raises `ValueError` with both
    - _Requirements: 2.1–2.8_

- [x] 4. Implement PDF loader
  - [x] 4.1 Write `core/loaders/pdf.py`
    - Decorate with `@register_loader`; set `extensions = [".pdf"]`
    - Implement `load(path)`: open with `fitz.open()`, iterate pages, call
      `_needs_ocr(raw_text)`, branch to `_ocr_page()` or native text
    - `_needs_ocr`: return `True` if `len(raw_text.strip()) < 50`
    - `_ocr_page`: render at 300 dpi, call `pytesseract.image_to_data(lang='fra+eng')`,
      normalise confidence to 0.0–1.0, raise `DocumentLoadError` on OCR failure
    - Set `ocr_used=False, confidence=1.0` for text-native pages
    - Set `doc_type=DocType.pdf`
    - Raise `DocumentLoadError` on corrupt file
    - Docstrings on class and all methods
    - _Requirements: 3.1–3.7_

  - [ ]* 4.2 Write property test for OCR threshold invariant
    - `tests/property/test_ocr_threshold.py`
    - **Property 7: OCR threshold invariant** — generate text strings with
      `st.text()` constrained to lengths 0–49 (must OCR) and 50–200 (must not OCR),
      mock `fitz` and `pytesseract`, assert `page.ocr_used` matches the branch taken
    - **Validates: Requirements 3.3, 3.6, 20.7**

  - [x] 4.3 Write unit tests for `core/loaders/pdf.py`
    - `tests/unit/test_loaders/test_pdf.py`
    - Test corrupt file raises `DocumentLoadError`
    - Test page with 49 stripped chars triggers OCR path; page with 50 chars does not
    - Test OCR failure raises `DocumentLoadError` with page number and reason
    - Test `ocr_used=True` and normalised confidence stored on OCR page
    - Test `doc_type` is `DocType.pdf`
    - _Requirements: 3.1–3.7_

- [x] 5. Implement DOCX loader
  - [x] 5.1 Write `core/loaders/docx.py`
    - Decorate with `@register_loader`; set `extensions = [".docx"]`
    - Implement `load(path)` using `python-docx`; walk XML to detect
      `w:lastRenderedPageBreak` and explicit page-break paragraphs as page boundaries
    - Fall back to one `Page` for the whole document if no boundary found
    - Record `heading_level` in `Page.metadata` for heading-styled paragraphs
    - Implement `_table_to_text`: cells joined with `\t`, rows with `\n`
    - Set `ocr_used=False, confidence=1.0` on every `Page`
    - Set `doc_type=DocType.docx`
    - Raise `LoaderError` on parse failure
    - Docstrings on class and all methods
    - _Requirements: 4.1–4.6_

  - [x] 5.2 Write unit tests for `core/loaders/docx.py`
    - `tests/unit/test_loaders/test_docx.py`
    - Test zero-page-break DOCX produces exactly one `Page`
    - Test explicit page break splits into multiple `Page` objects
    - Test heading paragraph records correct `heading_level` in metadata
    - Test table content appears in page text with tab/newline separators
    - Test corrupt DOCX raises `LoaderError`
    - Test `ocr_used=False` and `confidence=1.0` on every page
    - _Requirements: 4.1–4.6_

- [x] 6. Phase 1 integration gate
  - [x] 6.1 Write `tests/integration/test_gate1.py`
    - Use a real scanned-PDF fixture (all pages < 50 stripped chars): assert each
      `page.ocr_used is True` and `len(page.text) >= 1`
    - Use a real text-native PDF fixture (all pages ≥ 50 chars): assert each
      `page.ocr_used is False` and `len(page.text) >= 50`
    - Both tests must pass with actual `pytesseract` available; skip with
      `pytest.mark.skipif` when `tesseract` binary is absent
    - _Requirements: 19.1, 19.2_

---

### Phase 2 — Vertical Slice

- [x] 7. Implement text processing pipeline
  - [x] 7.1 Write `core/processing/cleaner.py`
    - Implement `TextCleaner.__init__` accepting optional `compound_words: set[str]`
    - Implement `clean_pages(pages)` operating on `list[tuple[int, str]]` for
      header/footer detection across consecutive pages
    - Apply cleaning in fixed order: (1) header/footer strip on 3+ consecutive pages,
      (2) soft/hard-hyphen joining, (3) whitespace normalisation (spaces, tabs, NBSP,
      CR → single ASCII space), (4) paragraph boundary collapse (2+ `\n` → exactly `\n\n`)
    - Implement `clean(text)` for single-string cleaning (skips step 1)
    - Return empty string for empty/whitespace-only input
    - Docstrings on class and all methods
    - _Requirements: 6.1–6.6_

  - [ ]* 7.2 Write property test for paragraph preservation
    - `tests/property/test_cleaner_props.py`
    - **Property 9: Cleaner paragraph preservation** — generate text with embedded
      `\n\n+` runs via `st.text()`, assert output contains no run of 3+ newlines and
      all 2+ newline runs are collapsed to exactly `\n\n`
    - **Validates: Requirements 6.4, 20.9** *(note: design labels this Property 9)*

  - [x] 7.3 Write unit tests for `core/processing/cleaner.py`
    - `tests/unit/test_processing/test_cleaner.py`
    - Test header stripped when line appears in same position on 3+ consecutive pages
    - Test header NOT stripped when it appears on only 2 consecutive pages
    - Test soft-hyphen (`U+00AD`) + newline joined into single word
    - Test hard-hyphen + newline joined when token not in compound-word dict
    - Test hard-hyphen + newline preserved when token IS in compound-word dict
    - Test empty string input returns empty string
    - Test cleaning order: header stripped before whitespace normalisation
    - _Requirements: 6.1–6.6_

  - [x] 7.4 Write `core/processing/chunker.py`
    - Implement `TextChunker` with `MAX_WORDS=600`, `OVERLAP_WORDS=100`
    - `chunk(doc_id, doc_type, pages)`: iterate pages, call `_split_page` per page,
      return flat `list[Chunk]`
    - `_split_page`: build word list, walk tokens; force new chunk at ATX heading
      (`^#{1,6}\s+\S`) or Setext heading (line entirely `=` or `-`); apply 100-word
      overlap between consecutive chunks
    - Assign UUID to each chunk's `id`; set `doc_id`, `page`, metadata
    - Return `[]` for empty/whitespace input
    - Docstrings on class and all methods
    - _Requirements: 7.1–7.6_

  - [ ]* 7.5 Write property test for chunker word-count bounds
    - `tests/property/test_chunker_props.py`
    - **Property 8: Chunker word-count bounds** — `st.text(min_size=1)` with arbitrary
      non-whitespace content; assert every produced `Chunk` has between 1 and 600 words
    - **Validates: Requirements 7.1, 20.8** *(note: design labels this Property 8)*

  - [x] 7.6 Write unit tests for `core/processing/chunker.py`
    - `tests/unit/test_processing/test_chunker.py`
    - Test whitespace-only input returns `[]`
    - Test ATX heading forces new chunk even below 600 words
    - Test Setext heading forces new chunk
    - Test overlap: second chunk shares last 100 words of first chunk
    - Test each chunk carries correct `doc_id`, `page`, `doc_type` in metadata
    - Test UUID assigned to each chunk id
    - _Requirements: 7.1–7.6_

  - [x] 7.7 Write `core/processing/embedder.py`
    - Implement `TextEmbedder` with `MODEL_NAME = "intfloat/multilingual-e5-base"` and
      `VECTOR_DIM = 768`
    - Load model in `__init__` via `sentence_transformers.SentenceTransformer`; raise
      `RuntimeError` if load fails
    - `embed(chunks)`: call `model.encode([c.text for c in chunks])`, return
      `list[tuple[Chunk, list[float]]]`; raise `ValueError` for any empty/whitespace text
    - Use module-level guard so the model is loaded at most once per process
    - Docstrings on class and all methods
    - _Requirements: 8.1–8.5_

  - [x] 7.8 Write unit tests for `core/processing/embedder.py`
    - `tests/unit/test_processing/test_embedder.py`
    - Mock `SentenceTransformer`; test `embed` returns one tuple per chunk
    - Test embedding vector length is 768
    - Test `ValueError` raised for empty-text chunk
    - Test model is not reloaded on second `embed` call (mock assert called once)
    - _Requirements: 8.1–8.5_

- [x] 8. Implement vector store
  - [x] 8.1 Write `core/store/__init__.py`
    - Define abstract `VectorStore` with methods: `add`, `search`, `exists`, `delete`
    - Full type signatures and docstrings
    - _Requirements: 10.1_

  - [x] 8.2 Write `core/store/chroma_store.py`
    - `import chromadb` — this is the **only** file in the codebase that may do so
    - Implement `ChromaStore(VectorStore)`: read `CHROMA_COLLECTION` and `CHROMA_PATH`
      from env vars; create/connect collection in `__init__`
    - `add(chunks)`: embed via `TextEmbedder`, upsert to Chroma; overwrite existing
      chunks for same `doc_id`; no-op for empty list; raise `StoreError` on failure
    - `search(query, k, filter)`: embed query, call `collection.query`; return
      `list[Chunk]` ranked by cosine similarity; return `[]` if filter matches nothing;
      raise `StoreError` on failure
    - `exists(doc_id)`: query for 1 chunk with `doc_id` filter; raise `StoreError` on
      failure
    - `delete(doc_id)`: call `collection.delete(where={"doc_id": doc_id})`; silent no-op
      if absent; raise `StoreError` on failure
    - Docstrings on class and all methods
    - _Requirements: 10.2–10.12_

  - [x] 8.3 Write unit tests for `core/store/chroma_store.py`
    - `tests/unit/test_store/test_chroma_store.py`
    - Mock `chromadb`; test `add` with empty list is no-op
    - Test `add` with existing `doc_id` overwrites previous chunks
    - Test `search` with filter returns only matching chunks
    - Test `exists` returns `True`/`False` correctly
    - Test `delete` with absent `doc_id` does not raise
    - Test each method raises `StoreError` when chromadb raises
    - Verify no other test file imports `chromadb` (import-boundary check)
    - _Requirements: 10.2–10.12, 21.7_

- [x] 9. Implement retriever
  - [x] 9.1 Write `core/rag/retriever.py`
    - Implement `Retriever(store: VectorStore)`
    - `retrieve(query, k, filter)`: fetch `min(k*4, total_available)` candidates from
      store, apply `_mmr`, return top `k` chunks each passed through `_annotate`
    - `_mmr(candidates, query_embedding, k, lambda_=0.5)`: iteratively select the chunk
      maximising `lambda_ * relevance - (1-lambda_) * max_similarity_to_selected`
    - `_annotate(chunk)`: return copy of chunk with `.text` suffixed with
      `[<doc_id>, page <N>]`; substitute `"unknown"` for absent metadata
    - Docstrings on class and all methods
    - _Requirements: 11.1–11.5_

  - [ ]* 9.2 Write property test for retrieval filter isolation
    - `tests/property/test_retriever_props.py`
    - **Property 4: Retrieval filter isolation** — build two sets of chunks with
      different `doc_id` values, ingest both, call `retrieve` with one `doc_id` as
      filter, assert zero returned chunks have a different `doc_id`
    - **Property 11: Citation suffix annotation** — `st.builds(Chunk, ...)`, call
      `_annotate`, assert `.text` ends with `[<doc_id>, page <N>]` pattern
    - **Validates: Requirements 11.4, 11.5, 20.4, 20.11** *(design Property 4 & 11)*

  - [x] 9.3 Write unit tests for `core/rag/retriever.py`
    - `tests/unit/test_rag/test_retriever.py`
    - Test `retrieve` with fewer than `k` available chunks returns all without error
    - Test citation suffix includes `doc_id` and `page` from metadata
    - Test missing `doc_id` metadata substitutes `"unknown"` in suffix
    - Test `filter` argument passed unchanged to store's `search`
    - _Requirements: 11.1–11.5_

- [x] 10. Implement LLM client
  - [x] 10.1 Write `core/llm/client.py`
    - Define `LLMBackend` protocol with `complete(prompt: str) -> str`
    - Implement `BedrockBackend`: read `BEDROCK_MODEL_ID` from env; call Bedrock
      Claude API via `boto3`; wrap any SDK exception in `RuntimeError`
    - Implement `OllamaBackend`: read `OLLAMA_BASE_URL` and `OLLAMA_MODEL_ID` from
      env; call Ollama HTTP API via `httpx`; wrap any exception in `RuntimeError`
    - Implement `_select_backend()`: return `OllamaBackend()` if `LLM_BACKEND=ollama`,
      else `BedrockBackend()`; call once at module import
    - Implement `complete(prompt)`: delegate to `_backend`
    - Implement `complete_json(prompt, schema)`: call `complete`, attempt JSON parse
      and `schema.model_validate`; on failure send one correction prompt with error
      detail and retry; raise `ValueError` if retry also fails
    - For every successful `complete_json` return: `model.model_validate(model.model_dump())`
      must pass
    - Docstrings on all public symbols
    - _Requirements: 12.1–12.10_

  - [ ]* 10.2 Write property test for `complete_json` round-trip validity
    - `tests/property/test_llm_props.py`
    - **Property 5: `complete_json` round-trip validity** — `st.builds(schema_class,
      ...)` with mocked LLM; assert `model.model_validate(model.model_dump())` raises no
      `ValidationError` for every returned model
    - **Validates: Requirements 12.9, 20.5**

  - [x] 10.3 Write unit tests for `core/llm/client.py`
    - `tests/unit/test_llm/test_client.py`
    - Test `complete_json` succeeds on first valid response (no retry)
    - Test `complete_json` retries once on first-invalid/second-valid response
    - Test `complete_json` raises `ValueError` when both responses fail validation
    - Test `LLM_BACKEND=ollama` selects `OllamaBackend`
    - Test SDK exception propagated as `RuntimeError` with backend name
    - Test no credentials appear in source (static analysis assertion)
    - Verify no other file imports boto3 or ollama directly
    - _Requirements: 12.1–12.10, 21.8_

- [x] 11. Implement engine orchestration
  - [x] 11.1 Write `core/engine.py`
    - Implement `Engine(store, retriever, packs)` with injected singletons
    - `ingest(path)`: read raw bytes, compute SHA-256, check `store.exists`; if cached
      return `doc_id`; else call `load_any`, `cleaner.clean_pages`, `chunker.chunk`,
      `embedder.embed`, `store.add`; track status as `pending`/`ready`/`error` in
      in-memory dict
    - `get_status(doc_id)`: return current `IngestionStatus`
    - `ask(doc_id, question)`: validate doc exists, `retriever.retrieve`, build prompt,
      `llm.complete`, `_parse_citations`; retry once if no citation found; return
      `"not found in document"` with empty citations on second miss
    - `run_task(app, task, doc_id, question)`: look up `TaskConfig`, retrieve chunks,
      render prompt template, call `complete_json`, run optional `python_check`, return
      validated model; raise `ValueError` for unknown app/task
    - Docstrings on class and all methods
    - _Requirements: 13.1–13.11_

  - [x] 11.2 Write unit tests for `core/engine.py`
    - `tests/unit/test_engine.py`
    - Test `ingest` returns cached `doc_id` without running pipeline on second call
    - Test `ingest` sets status to `"ready"` on success and `"error"` on exception
    - Test `ask` raises `ValueError` for unknown `doc_id`
    - Test `ask` returns `"not found in document"` when both LLM responses lack citations
    - Test `run_task` raises `ValueError` for unknown app name
    - Test `run_task` raises `ValueError` for unknown task name
    - Test `run_task` propagates `python_check`'s `ValueError` unchanged
    - _Requirements: 13.1–13.11_

- [x] 12. Implement pack loader
  - [x] 12.1 Write `core/packs.py`
    - Define `TaskConfig` and `PackConfig` Pydantic v2 models with
      `arbitrary_types_allowed=True`
    - `load_packs(apps_dir)`: glob `apps/*/app.yaml`, validate required fields, verify
      `name` matches directory, check prompt files exist, import `schemas.py` via
      `importlib`, resolve `output` class and `python_check` function, validate
      `retrieval.k` in 1–50; raise `ValueError` naming the offending field/file/class
      on first error; log warning and return `{}` if no packs found
    - `register_routes(packs, app, engine)`: for each task register
      `POST /{name}/{doc_id}/{task_id}` on the FastAPI app
    - `register_mcp_tools(packs, mcp, engine)`: register `{name}_{task_id}` tools
    - `register_gradio_tabs(packs, engine)`: return one `gr.Tab` per pack with one
      sub-section per task
    - Docstrings on all public functions
    - _Requirements: 14.1–14.13_

  - [x] 12.2 Write unit tests for `core/packs.py`
    - `tests/unit/test_packs.py`
    - Test missing required field raises `ValueError` naming the field
    - Test `name` mismatch raises `ValueError` with both values
    - Test missing prompt file raises `ValueError` with the path
    - Test missing output class raises `ValueError` naming class and pack
    - Test `retrieval.k` outside 1–50 raises `ValueError`
    - Test no `app.yaml` files found logs warning and returns `{}`
    - Test valid pack loads successfully and returns correct `PackConfig`
    - _Requirements: 14.1–14.13_

- [x] 13. Implement Legal App Pack
  - [x] 13.1 Write `apps/legal/schemas.py`
    - Define `RiskLevel` enum: `low`, `medium`, `high`
    - Define `Clause` model: `title: str`, `text: str`, `risk_level: RiskLevel`,
      `source_page: int`
    - Define `ClauseList` container: `clauses: list[Clause]`
    - Define `MissingClause` model: `clause_type: str`, `reason: str`, `source_page: int`
    - Define `MissingClauseList` container: `missing_clauses: list[MissingClause]`
    - Define `LegalAnswer` model: `answer: str`, `source_page: int`
    - Full type hints and docstrings
    - _Requirements: 14.1–14.5 (pack contract)_

  - [x] 13.2 Write `apps/legal/prompts/clauses.md`
    - Include `{context}` placeholder for retrieved chunks
    - Instruct model: use only context, cite page numbers, say "not found in document"
      if absent
    - Instruct model to classify each clause as `low`/`medium`/`high` risk
    - End with JSON output block matching `ClauseList` schema shape
    - _Requirements: 14.4 (prompt exists)_

  - [x] 13.3 Write `apps/legal/app.yaml`
    - Set `name: legal`, `display_name: "The Crypt Keeper"`, description
    - Define `clauses` task: prompt path, output `ClauseList`, `retrieval.k: 20`
    - _Requirements: 14.1–14.8_

- [x] 14. Implement HTTP API
  - [x] 14.1 Write `api/main.py`
    - Instantiate `Engine`, `ChromaStore`, `TextEmbedder`, `TextChunker`, `TextCleaner`,
      `Retriever` at startup; inject into `Engine`
    - Call `load_packs` and `register_routes` at startup
    - `POST /documents/upload`: accept multipart file ≤ 50 MB; validate type (PDF/DOCX/
      XLSX/CSV); start ingestion as FastAPI `BackgroundTask`; return `{doc_id, status}`
      within 2 s; return HTTP 422 for size/type violations
    - `GET /documents/{id}`: return document metadata + `ingestion_status`; return
      HTTP 404 if not found
    - `POST /documents/{id}/ask`: accept `{question: str}` 1–2000 chars; return
      `{answer, citations}`; return HTTP 409 if status is `pending`/`error`
    - Map `DocBonesError` subclasses to appropriate HTTP status codes
    - Enable OpenAPI documentation for all routes
    - _Requirements: 15.1–15.10_

  - [x] 14.2 Write unit tests for `api/main.py`
    - `tests/unit/test_api.py`
    - Use `httpx.AsyncClient` with FastAPI `TestClient`
    - Test file > 50 MB returns HTTP 422
    - Test unsupported file type returns HTTP 422
    - Test upload returns `doc_id` and `status: "processing"` within 2 s
    - Test `GET /documents/{id}` returns HTTP 404 for unknown id
    - Test `/ask` returns HTTP 409 when status is `pending`
    - _Requirements: 15.1–15.10_

- [x] 15. Write remaining Phase 2 property tests
  - [ ]* 15.1 Write `tests/property/test_sha256_identity.py`
    - **Property 1: SHA-256 identity** — `st.binary(min_size=1, max_size=10*1024*1024)`;
      mock full pipeline; assert `doc_id == hashlib.sha256(raw).hexdigest()`
    - **Validates: Requirements 1.8, 20.1**

  - [ ]* 15.2 Write `tests/property/test_ingestion_idempotency.py`
    - **Property 2: Ingestion idempotency** — ingest same bytes twice with mocked store;
      assert same `doc_id` returned and chunk count unchanged after second call
    - **Validates: Requirements 9.2, 9.4, 9.5, 20.2**

  - [ ]* 15.3 Write `tests/property/test_chunk_metadata.py`
    - **Property 3: Chunk metadata completeness** — generate arbitrary pages, run
      `TextChunker.chunk`; assert every `Chunk.metadata` contains `doc_id`, `page`,
      `doc_type` as non-None strings
    - **Validates: Requirements 1.9, 20.3**

  - [ ]* 15.4 Write `tests/property/test_retrieval_filter.py`
    - **Property 4: Retrieval filter isolation** — build two `doc_id` sets in mock
      store, call `retrieve` filtered to one; assert zero chunks from the other `doc_id`
    - **Validates: Requirements 11.5, 20.4**

  - [ ]* 15.5 Write `tests/property/test_complete_json_roundtrip.py`
    - **Property 5: `complete_json` round-trip** — mocked LLM returning valid JSON;
      assert `model.model_validate(model.model_dump())` never raises
    - **Validates: Requirements 12.9, 20.5**

- [x] 16. Phase 2 integration gate
  - [x] 16.1 Write `tests/integration/test_gate2.py`
    - Upload a PDF contract fixture via `POST /documents/upload`
    - Wait for `ingestion_status == "ready"` (poll `GET /documents/{id}` with timeout)
    - Call the Legal `clauses` route; assert every item in the response has
      `source_page > 0` as an integer
    - _Requirements: 19.3_

---

### Phase 3 — Costumes

- [x] 17. Implement XLSX and CSV loader
  - [x] 17.1 Write `core/loaders/excel.py`
    - Implement `XLSXLoader`: `extensions=[".xlsx"]`; `load(path)` reads each sheet
      with pandas + openpyxl; one `Page` per sheet (1-based number, sheet name as label);
      call `_sheet_to_text(df)` for page text; raise `LoaderError` on file/sheet failure
    - Implement `CSVLoader`: `extensions=[".csv"]`; one `Page` (number=1); same
      `_sheet_to_text` helper
    - `_sheet_to_text(df)`: header row + first 5 data rows + per-numeric-column stats
      (min, max, mean rounded to 2 decimal places); empty DataFrame → columns only
    - Both set `ocr_used=False, confidence=1.0`
    - Raise `LoaderError` with file path and failing sheet name on any parse error
    - Docstrings on all public symbols
    - _Requirements: 5.1–5.9_

  - [x] 17.2 Write unit tests for `core/loaders/excel.py`
    - `tests/unit/test_loaders/test_excel.py`
    - Test multi-sheet XLSX produces one `Page` per sheet in workbook order
    - Test CSV produces exactly one `Page` with number=1
    - Test sheet with no data rows produces page with only column names
    - Test numeric column stats appear with correct rounding
    - Test corrupt XLSX raises `LoaderError` naming the file and sheet
    - Test corrupt CSV raises `LoaderError` naming the file
    - _Requirements: 5.1–5.9_

- [x] 18. Complete Legal App Pack
  - [x] 18.1 Write `apps/legal/prompts/missing_clauses.md`
    - Include `{context}`, instruct model to identify standard legal clauses absent from
      the document, cite page context, say "not found in document" if applicable
    - JSON output block matching `MissingClauseList` schema
    - _Requirements: 14.4_

  - [x] 18.2 Write `apps/legal/prompts/ask.md`
    - Include `{context}` and `{question}`, instruct model to answer only from context,
      cite page numbers, say "not found in document" if absent
    - JSON output block matching `LegalAnswer` schema
    - _Requirements: 14.4_

  - [x] 18.3 Update `apps/legal/app.yaml`
    - Add `missing_clauses` task: prompt path, output `MissingClauseList`, `k: 15`
    - Add `ask` task: prompt path, output `LegalAnswer`, `k: 10`
    - _Requirements: 14.1–14.8_

- [x] 19. Build Academic App Pack
  - [x] 19.1 Write `apps/academic/schemas.py`
    - Define `DocumentSummary` model: `title: str`, `abstract: str`, `key_points:
      list[str]`, `source_page: int`
    - Define `QuizQuestion` model: `question: str`, `options: list[str]`,
      `correct_answer: str`, `source_page: int`
    - Define `QuizList` container: `questions: list[QuizQuestion]`
    - Define `QuizCheckResult` model: `question: str`, `is_correct: bool`,
      `explanation: str`, `source_page: int`
    - Define `QuizCheckList` container: `results: list[QuizCheckResult]`
    - Full type hints and docstrings
    - _Requirements: 14.1–14.5 (pack contract)_

  - [x] 19.2 Write `apps/academic/prompts/summary.md`
    - Include `{context}`, instruct model to summarise using only the context, cite page
      numbers for every key point, use "not found in document" if absent
    - Use a map-reduce phrasing: summarise chunks then synthesise
    - JSON output block matching `DocumentSummary` schema
    - _Requirements: 14.4_

  - [x] 19.3 Write `apps/academic/prompts/quiz.md`
    - Include `{context}`, instruct model to generate multiple-choice questions from the
      context only, cite source page, say "not found in document" if content insufficient
    - JSON output block matching `QuizList` schema
    - _Requirements: 14.4_

  - [x] 19.4 Write `apps/academic/prompts/quiz_check.md`
    - Include `{context}` and `{question}` (the submitted answer), instruct model to
      evaluate correctness using only the context, cite page, say "not found in document"
      if relevant content is absent
    - JSON output block matching `QuizCheckList` schema
    - _Requirements: 14.4_

  - [x] 19.5 Write `apps/academic/app.yaml`
    - Set `name: academic`, `display_name: "The Grimoire"`, description
    - Define `summary` task: prompt path, output `DocumentSummary`, `k: 20`
    - Define `quiz` task: prompt path, output `QuizList`, `k: 15`
    - Define `quiz_check` task: prompt path, output `QuizCheckList`, `k: 10`
    - _Requirements: 14.1–14.8_

- [x] 20. Implement MCP server
  - [x] 20.1 Write `mcp_server.py`
    - Instantiate `FastMCP`; reuse the same `Engine` instance created at API startup
    - Register `ingest` tool: accepts file path string 1–4096 chars; call
      `engine.ingest`; return `doc_id` or error response on failure
    - Register `ask` tool: accepts `doc_id` and `question` 1–2048 chars; return
      `AnswerWithCitations` or error if `doc_id` not found
    - Register `run_task` tool: accepts `app`, `task`, `doc_id`, optional `question`;
      substitute empty string for absent `question`; return validated model or error
    - Call `register_mcp_tools(packs, mcp, engine)` after `load_packs`
    - Docstrings on all tool functions
    - _Requirements: 16.1–16.9_

  - [x] 20.2 Write unit tests for `mcp_server.py`
    - `tests/unit/test_mcp_server.py`
    - Mock `Engine`; test `ingest` tool returns `doc_id` on success
    - Test `ingest` tool returns error when file path does not exist
    - Test `ask` tool returns error when `doc_id` not found
    - Test `run_task` tool substitutes empty string for absent `question`
    - _Requirements: 16.1–16.9_

- [x] 21. Implement Gradio UI
  - [x] 21.1 Write `ui_gradio.py`
    - Build Gradio app with dark purple background and orange accent (custom CSS)
    - Upload area accepting PDF/DOCX/XLSX/CSV up to 50 MB with visible format label
    - Call `register_gradio_tabs(packs, engine)` to build one tab per App Pack, one
      sub-section per task
    - Each task sub-section: input fields for `doc_id` + optional question, submit
      button, output textbox with 60 s timeout, error message display on failure
    - For the Legal pack: map `low` → `"Safe 🕯️"`, `medium` → `"Haunted 👻"`,
      `high` → `"Deadly 💀"` in the display layer only; underlying values remain strings
    - Preserve file selection state on upload failure
    - _Requirements: 17.1–17.7_

  - [x] 21.2 Write unit tests for `ui_gradio.py`
    - `tests/unit/test_ui_gradio.py`
    - Test risk-level mapping function maps all three values correctly
    - Test unknown risk level passes through unchanged (no crash)
    - Test `register_gradio_tabs` creates one tab per pack in the loaded packs dict
    - _Requirements: 17.6, 17.7_

- [x] 22. Implement automation hooks
  - [x] 22.1 Write `scripts/validate_pack.py`
    - Accept `app.yaml` path as CLI argument
    - Validate required fields, prompt file existence, and schema class importability
    - Print structured error messages identifying the specific missing field/file/class
    - Exit with code 1 on any validation failure, 0 on success
    - _Requirements: 18.1, 18.4_

  - [x] 22.2 Write `scripts/ingest_smoke.py`
    - Accept sample file path as CLI argument
    - Run ingestion pipeline and print chunk count on success
    - Print error message identifying file path and failing step on failure
    - Exit with code 1 on failure, 0 on success
    - _Requirements: 18.3, 18.5_

  - [x] 22.3 Write `.kiro/hooks/validate_app_yaml.json`
    - Trigger: `PostFileSave`, matcher: `apps/.*/app\\.yaml`
    - Action: run `scripts/validate_pack.py` with the saved file path
    - On validation pass: generate/overwrite
      `tests/smoke/test_<name>_smoke.py` with one smoke test per task
    - _Requirements: 18.1, 18.2, 18.4_

  - [x] 22.4 Write `.kiro/hooks/ingest_sample.json`
    - Trigger: `PostFileCreate`, matcher: `data/samples/.*`
    - Action: run `scripts/ingest_smoke.py` with the created file path within 60 s
    - _Requirements: 18.3, 18.5_

- [x] 23. Phase 3 integration gate
  - [x] 23.1 Write `tests/integration/test_gate3.py`
    - For each of `clauses`, `missing_clauses`, `ask` (Legal) and `summary`, `quiz`,
      `quiz_check` (Academic): call via FastAPI route, MCP tool, and Gradio UI adapter
    - Assert every response conforms to its declared Pydantic output schema
    - On schema mismatch: fail with message stating interface, task id, and failing field
    - _Requirements: 19.4, 19.5_

---

### Phase 4 — Delivery

- [x] 24. Add documentation and sample data
  - [x] 24.1 Write `README.md`
    - Install in 3 commands using `uv`
    - Start server command
    - "Build your own costume in 5 steps" section referencing App Pack conventions
    - List out-of-scope items as "next steps"
    - _Requirements: 19.8_

  - [x] 24.2 Write `MIT LICENSE`
    - Standard MIT license text with correct year and project name
    - _Requirements: 19.8_

  - [x] 24.3 Add `data/samples/` files
    - Add one sample PDF (text-native), one DOCX, one XLSX (multi-sheet), one CSV
    - Each file must be non-trivial (at least 2 pages / 5 rows of real content)
    - _Requirements: 19.8_

- [x] 25. Write remaining property tests
  - [ ]* 25.1 Write `tests/property/test_run_task_type.py`
    - **Property 6: `run_task` type correctness** — mocked pack + LLM; assert returned
      object is `isinstance` of the class declared in `TaskConfig.output_class`
    - **Validates: Requirements 13.10, 20.6**

  - [ ]* 25.2 Write `tests/property/test_chunker_bounds.py`
    - **Property 8: Chunker word-count bounds** (exhaustive variant) — larger text
      corpus via `st.text(min_size=100)`; assert every chunk word count ∈ [1, 600]
    - **Validates: Requirements 7.1**

  - [ ]* 25.3 Write `tests/property/test_cleaner_paragraphs.py`
    - **Property 9: Cleaner paragraph preservation** (stand-alone file) — assert no
      3+ newline runs in output and all 2+ newline runs collapsed to exactly `\n\n`
    - **Validates: Requirements 6.4**

  - [ ]* 25.4 Write `tests/property/test_to_text_ordering.py`
    - **Property 10: `Document.to_text()` ordering** — shuffled page lists; assert
      output page texts appear in strictly ascending `page.number` order
    - **Validates: Requirements 1.4**

  - [ ]* 25.5 Write `tests/property/test_citation_suffix.py`
    - **Property 11: Citation suffix annotation** — arbitrary `Chunk` instances; assert
      `retrieve`-annotated text ends with `[<doc_id>, page <N>]` or `unknown` variant
    - **Validates: Requirements 11.4**

- [x] 26. Phase 4 integration gate
  - [x] 26.1 Write `tests/integration/test_gate4.py`
    - Ingest one sample of each format (PDF, DOCX, XLSX, CSV); assert each succeeds and
      produces ≥ 1 retrievable chunk
    - For every task across all loaded App Packs: call via FastAPI route, assert
      schema-valid JSON response with ≥ 1 field containing a non-zero `source_page`
    - _Requirements: 19.6, 19.7_

---

## Implementation notes (Phases 2-4)

Phase 1 was implemented task by task in Kiro. Phases 2-4 were implemented from this same
spec with Claude Code after the Kiro credits ran out. Deviations from the design:

- The Gate 1 sample (one digit per page) produced empty text with real Tesseract; it was
  replaced by a 3-page scanned contract, and `test_gate1.py` gained a real-OCR test.
- `LLMClient` wraps the backend (injectable for tests); module-level `complete` /
  `complete_json` remain. Ollama uses structured outputs (`format` = JSON schema).
- `run_task` always adds `{"doc_id": ...}` to the retrieval filter so a task never reads
  another document.
- Typed errors `UnknownDocumentError`, `UnknownTaskError`, `LLMOutputError` subclass both
  `DocBonesError` and `ValueError`, so the API maps them to 404/404/502.
- `register_gradio_tabs` lives in `ui_gradio.py` (keeps Gradio out of `core/`).
- Hooks are `.kiro/hooks/*.kiro.hook` files that ask the agent to run
  `scripts/validate_pack.py` and `scripts/ingest_smoke.py`.
- Optional property tests (`*`) were not written.

## Notes

- Tasks marked with `*` are optional property/unit tests that can be skipped for a faster MVP build; all non-starred tasks are required.
- Each task references specific requirements from `requirements.md` for traceability.
- Checkpoints are embedded in the phase gate tasks (tasks 6.1, 16.1, 23.1, 26.1).
- The import-boundary rules (chromadb only in `chroma_store.py`, Bedrock/Ollama only in `client.py`) are enforced both by unit test assertions and by convention — ruff custom rules can be added later.
- All public symbols need docstrings; functions must stay ≤ 30 lines per style rules.
- Phase gates must pass before proceeding: Gate 1 before Phase 2, Gate 2 before Phase 3, Gate 3 before Phase 4.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1", "1.2"] },
    { "id": 1, "tasks": ["2.1"] },
    { "id": 2, "tasks": ["2.2", "2.3", "3.1"] },
    { "id": 3, "tasks": ["3.2", "4.1"] },
    { "id": 4, "tasks": ["4.2", "4.3", "5.1"] },
    { "id": 5, "tasks": ["5.2", "6.1"] },
    { "id": 6, "tasks": ["7.1", "8.1"] },
    { "id": 7, "tasks": ["7.2", "7.3", "7.4", "8.2"] },
    { "id": 8, "tasks": ["7.5", "7.6", "7.7", "8.3", "9.1"] },
    { "id": 9, "tasks": ["7.8", "9.2", "9.3", "10.1"] },
    { "id": 10, "tasks": ["10.2", "10.3", "11.1"] },
    { "id": 11, "tasks": ["11.2", "12.1"] },
    { "id": 12, "tasks": ["12.2", "13.1"] },
    { "id": 13, "tasks": ["13.2", "13.3", "14.1"] },
    { "id": 14, "tasks": ["14.2", "15.1", "15.2", "15.3", "15.4", "15.5"] },
    { "id": 15, "tasks": ["16.1"] },
    { "id": 16, "tasks": ["17.1", "18.1", "18.2", "18.3", "19.1"] },
    { "id": 17, "tasks": ["17.2", "19.2", "19.3", "19.4", "19.5", "20.1"] },
    { "id": 18, "tasks": ["20.2", "21.1", "22.1", "22.2"] },
    { "id": 19, "tasks": ["21.2", "22.3", "22.4"] },
    { "id": 20, "tasks": ["23.1"] },
    { "id": 21, "tasks": ["24.1", "24.2", "24.3", "25.1", "25.2", "25.3", "25.4", "25.5"] },
    { "id": 22, "tasks": ["26.1"] }
  ]
}
```
