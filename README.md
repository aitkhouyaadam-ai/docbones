# 🦴 DocBones

**The engine is the skeleton. Your app is the costume.**

**Live demo: https://docbones.vercel.app** (HTTP API docs: https://docbones.vercel.app/docs)

DocBones is a reusable Python skeleton for document-intelligence apps, built for the
Kiroween hackathon (category **Skeleton Crew**).

One domain-agnostic engine ingests PDF (text and scanned), Word, Excel and CSV files, indexes
them with RAG and returns schema-validated JSON with page citations. A new app, called a
**costume** (App Pack), is just a folder: `app.yaml` + `schemas.py` + `prompts/`. The engine
turns every task of every costume into an HTTP route, an MCP tool and a Gradio tab
automatically, with no engine code to write.

| Costume | Folder | Tasks |
|---|---|---|
| The Crypt Keeper (contracts) | `apps/legal/` | `clauses`, `missing_clauses`, `ask` |
| The Grimoire (courses) | `apps/academic/` | `summary`, `quiz`, `quiz_check` |
| The Ledger of the Dead (invoices) | `apps/invoice/` | generated live by Kiro during the demo |

## Install in 3 commands

Requirements: Python 3.12+, [uv](https://docs.astral.sh/uv/),
[Tesseract](https://github.com/tesseract-ocr/tesseract) with the `eng` and `fra` languages
(for scanned PDFs), and either Amazon Bedrock access or [Ollama](https://ollama.com).

```bash
git clone <this repository> && cd docbones
uv sync --extra local --extra dev
cp .env.example .env   # then choose the LLM backend in .env
```

For a local LLM: `ollama pull qwen2.5:3b` and set `LLM_BACKEND=ollama` in `.env`.
On a CPU-only laptop each task takes a few minutes; Bedrock (Claude) answers in seconds.

## Online edition (Vercel)

The live demo runs the **same engine, App Packs, prompts and schemas** as the local version.
A Vercel Function has no GPU, no Tesseract binary, no persistent disk and a 500 MB size limit,
so `core/cloud.py` swaps only the heavy local components for hosted ones:

| Local edition | Online edition |
|---|---|
| Gradio UI (`ui_gradio.py`) | Same look, plain HTML/JS (`web/`), served by `app.py` |
| `multilingual-e5-base` + Chroma | Hosted multilingual embeddings + Vercel Blob (`core/store/blob_store.py`) |
| Tesseract OCR | A vision model reads scanned pages (`core/loaders/pdf.py`, `OCR_BACKEND=vision`) |
| Bedrock / Ollama | Gemini (free key) or Vercel AI Gateway, through the OpenAI-compatible backend |

Deploy your own copy:

```bash
npx vercel link                                  # create or pick a Vercel project
npx vercel blob store add docbones-store         # then connect it to the project
npx vercel env add GEMINI_API_KEY production     # free key from https://aistudio.google.com/apikey
npx vercel deploy --prod
```

Without `GEMINI_API_KEY`, the app uses Vercel AI Gateway. Run the online edition locally with
`uv run uvicorn app:app --reload` (put `GEMINI_API_KEY` in `.env`). Online, uploads are limited
to 4 MB (Vercel request limit) and are ingested synchronously.

## Run it

```bash
uv run python ui_gradio.py                 # demo UI on http://127.0.0.1:7860
uv run uvicorn api.main:app --reload       # HTTP API, docs on http://127.0.0.1:8000/docs
uv run python mcp_server.py                # MCP server (Kiro starts it from .kiro/settings/mcp.json)
uv run pytest -q                           # tests (no LLM or model download needed)
```

The first start downloads the `intfloat/multilingual-e5-base` embeddings model (about 1 GB).

### HTTP API

| Route | What it does |
|---|---|
| `POST /documents/upload` | Upload a PDF/DOCX/XLSX/CSV (max 50 MB); ingestion runs in the background |
| `GET /documents/{doc_id}` | Status (`pending`, `ready`, `error`), pages, OCR confidence |
| `POST /documents/{doc_id}/ask` | Question answered with `[doc_id, page N]` citations |
| `GET /apps` | Installed costumes and their tasks |
| `POST /{app}/{doc_id}/{task}` | Any costume task, e.g. `POST /legal/{doc_id}/clauses` |

## Build your own costume in 5 steps

1. Create `apps/<name>/` with an empty `prompts/` folder.
2. In `apps/<name>/schemas.py`, write one Pydantic model per task. Give every fact taken from
   the document a `source_page: int` field.
3. Write one prompt per task in `prompts/<task>.md`. Put `{context}` where the retrieved text
   goes (and `{question}` for user input), and tell the model to use only the context.
4. Declare the tasks in `apps/<name>/app.yaml`:

   ```yaml
   name: invoice
   display_name: "The Ledger of the Dead"
   description: "Invoice reader"
   tasks:
     - id: extract
       prompt: prompts/extract.md
       output: InvoiceData
       retrieval: {k: 5}
       python_check: check_totals   # optional deterministic check in schemas.py
   ```

5. Restart. `POST /invoice/{doc_id}/extract`, the MCP tool `invoice_extract` and a Gradio tab
   now exist. Check the pack with `uv run python scripts/validate_pack.py apps/invoice/app.yaml`.

The full contract is in [.kiro/steering/app-pack-conventions.md](.kiro/steering/app-pack-conventions.md).

## How it works

```
file -> loader (PDF + per-page OCR, DOCX, XLSX/CSV) -> Document > Page > Chunk
     -> cleaner -> chunker (600 words, 100 overlap) -> e5 embeddings -> Chroma
question/task -> retriever (top-k*4 + MMR, filtered to the document) -> prompt from the costume
     -> LLM (Bedrock, Ollama or any OpenAI-compatible API) -> JSON validated by Pydantic (1 corrective retry) -> python_check
```

- Pages with fewer than 50 characters of text are rendered at 300 dpi and OCR'd (`fra+eng`);
  the OCR confidence is kept and shown.
- A file is identified by the SHA-256 of its bytes, so uploading it again costs nothing.
- `core/` contains no legal, academic or invoice logic: everything domain-specific lives in `apps/`.

## Built with Kiro

The `.kiro/` folder is part of the project:

- **Specs**: `.kiro/specs/engine/` holds the requirements (21 EARS requirements), the design and
  the 26 tasks in 4 gated phases.
- **Steering**: product, Python style, App Pack conventions (used to generate a costume from a
  short prompt), legal disclaimer.
- **Hooks**: saving an `app.yaml` validates the pack and regenerates its smoke test; adding a
  file to `data/samples/` runs an ingestion smoke test.
- **MCP**: `mcp_server.py` lets Kiro ingest and analyse documents from the IDE.

## Next steps (out of scope for the hackathon)

Audio transcription, handwriting, image files, study tracking, API-key auth, comparing two
contract versions, Anki export, persistent ingestion status.

## License

MIT. The sample documents in `data/samples/` are invented for this project. Legal outputs are
informational only and are not legal advice.
