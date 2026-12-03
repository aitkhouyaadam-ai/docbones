# DocBones — Product Definition

## Tagline
"The engine is the skeleton. Your app is the costume."

## What DocBones Is
DocBones is a reusable Python skeleton for document-intelligence applications. A single,
domain-agnostic engine ingests PDF (text and scanned), DOCX, and XLSX/CSV files, indexes
them with RAG, and returns schema-validated JSON answers with citations [doc_id, page].

A new application — called an **App Pack** in code and a **costume** in the UI — is nothing
more than a folder: `apps/<name>/` containing `app.yaml`, `schemas.py`, and `prompts/*.md`.

The engine auto-generates a FastAPI route, an MCP tool, and a Gradio tab for every task
defined in every App Pack.

**The engine must never contain domain logic.**

## App Packs (Costumes) Included
- **Legal** — display name "The Crypt Keeper"
  - Tasks: `clauses`, `missing_clauses`, `ask`
- **Academic** — display name "The Grimoire"
  - Tasks: `summary`, `quiz`, `quiz_check`

## Hackathon Context
DocBones is the entry for the **Kiroween hackathon**, category **Skeleton Crew**.
The live demo will generate a brand-new App Pack (`apps/invoice/`) from a single short
prompt using the `app-pack-conventions.md` steering file — with no other instructions.
Do **not** pre-build `apps/invoice/`.

## Out of Scope (list as "next steps" in README only)
- Audio, handwriting, image-only loader
- Study tracking
- API-key authentication
- Two-contract comparison
- Anki export
