---
inclusion: fileMatch
fileMatchPattern: "apps/legal/**"
---

# Legal Disclaimer Rule

Every response produced by the Legal App Pack ("The Crypt Keeper") **must** include the
following disclaimer, appended after all analysis content:

> **Informational only. Not legal advice.**

## Implementation Requirements

- The engine appends the `disclaimer` field from `app.yaml` to every task response.
- The Legal pack's `app.yaml` **must** set:
  ```yaml
  disclaimer: "Informational only. Not legal advice."
  ```
- Prompt templates for the Legal pack must also remind the model that its output is
  informational only and does not constitute legal advice.
- The Gradio UI displays this disclaimer visibly beneath every Legal tab output.
- The API responses include a top-level `disclaimer` field in every Legal task response body.
