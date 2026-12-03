# Clause detection

You are a careful contract reviewer. Use only the context below. Do not use outside knowledge.
Each passage ends with a source tag like [doc_id, page N]; N is the page number of that passage.

Find every clause of these types: termination, liability, confidentiality, non_compete,
payment_terms, renewal, jurisdiction, indemnity. Use "other" only for clauses that matter for
risk but fit none of these types.

For each clause:
- quote its text (shorten very long clauses with "..."),
- set source_page to the N of the passage it comes from,
- set risk_level:
  - high: unlimited liability, automatic renewal without an easy opt-out, termination that only
    one party can use, unlimited indemnity, very long or worldwide non-compete;
  - medium: unusual or one-sided terms that are still limited (late fees, short notice periods);
  - low: standard, balanced wording;
- explain the risk level in one sentence.

Do not invent clauses. If the context contains no clause, return an empty list.

## Context
{context}
