# App Pack Conventions

An App Pack is a self-contained folder that teaches DocBones a new document-intelligence
task. The engine discovers, validates, and wires up every App Pack automatically — no
changes to engine code are ever needed.

---

## Folder Layout

```
apps/<name>/
    app.yaml          # Pack manifest (required)
    schemas.py        # Pydantic v2 output models, one per task (required)
    prompts/
        <task_id>.md  # Prompt template for each task (required)
```

`<name>` must be a valid Python identifier, lowercase, underscores allowed.

---

## app.yaml — Full Specification

```yaml
name: <name>                    # matches folder name, snake_case
display_name: "<spooky name>"   # shown in Gradio tabs and MCP tool descriptions
description: "<one sentence>"   # what this pack analyses

disclaimer: "<optional string>" # appended to every response if present

tasks:
  - id: <task_id>               # snake_case; becomes the URL segment and MCP tool suffix
    prompt: prompts/<file>.md   # path relative to this folder
    output: <ClassName>         # Pydantic class defined in schemas.py
    retrieval:
      k: <int>                  # number of chunks to retrieve (1–50)
      filter: <dict|null>       # optional Chroma metadata filter
    python_check: <func|null>   # optional: name of a deterministic function in schemas.py
```

Every field listed above is **required** except `disclaimer`, `retrieval.filter`, and
`python_check`.

---

## schemas.py — Rules

- One **Pydantic v2** model per task output.
- Every field that is sourced from document content **must** include `source_page: int`.
- List outputs wrap items in a container model (e.g. `ClauseList` containing
  `clauses: list[Clause]`).
- `python_check` functions are **deterministic**, take the validated output model as their
  only argument, and raise `ValueError` with a human-readable message on failure.

```python
# Minimal example
from pydantic import BaseModel

class MyItem(BaseModel):
    text: str
    source_page: int

class MyTaskOutput(BaseModel):
    items: list[MyItem]
```

---

## prompts/<task_id>.md — Rules

Every prompt template **must**:

1. Include `{context}` — the retrieved chunks injected by the engine.
2. Optionally include `{question}` — a free-text question from the caller.
3. Instruct the model to use **only** the provided context.
4. Instruct the model to cite the page number of every fact it uses.
5. Instruct the model to say **"not found in document"** rather than guess.
6. End with a JSON output block that matches the shape of the task's output model.

```markdown
# <Task Display Name>

Use only the information in the context below. Do not use outside knowledge.
For every fact you include, cite the page number in brackets, e.g. [page 3].
If information is not present in the context, write "not found in document".

## Context
{context}

## Question (if applicable)
{question}

## Output
Return a JSON object that matches this schema: ...
```

---

## What the Engine Does Automatically

For each task in each App Pack the engine registers:

| Artifact | Pattern |
|---|---|
| FastAPI route | `POST /{name}/{doc_id}/{task_id}` |
| MCP tool | `{name}_{task_id}` |
| Gradio tab | `{display_name} › {task_id}` |

---

## Generating a New App Pack (5 Steps)

1. Create `apps/<name>/` with `app.yaml`, `schemas.py`, `prompts/`.
2. Define one Pydantic model per task in `schemas.py` (include `source_page` on sourced fields).
3. Write one prompt file per task in `prompts/` following the rules above.
4. Fill in `app.yaml` referencing those models and prompts.
5. Restart the server — the engine discovers and wires everything automatically.

No changes to `core/` or `api/` are ever required.

---

## Invoice App Pack — Live Demo Seed

> This section exists solely so that `apps/invoice/` can be generated from a single
> short prompt during a live demo, with no other instructions needed.

**Typical tasks for an invoice pack:**
- `line_items`: extract each line (description, quantity, unit_price, total, source_page).
- `summary`: vendor, buyer, invoice number, date, total_amount, currency, due_date, source_page.
- `ask`: free question answered with citations.

**Suggested schemas sketch:**

```python
class LineItem(BaseModel):
    description: str
    quantity: float
    unit_price: float
    total: float
    source_page: int

class InvoiceSummary(BaseModel):
    vendor: str
    buyer: str
    invoice_number: str
    date: str
    total_amount: float
    currency: str
    due_date: str | None
    source_page: int
```
