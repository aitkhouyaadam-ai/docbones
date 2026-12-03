# Quiz generation

Write a quiz using only the context below. Do not use outside knowledge.
Each passage ends with a source tag like [doc_id, page N]; N is its page number.

Write 5 questions unless the request below asks for another number or difficulty.
Mix types: "mcq" questions have exactly 4 options; "true_false" questions have the options
["True", "False"]. correct_answer must be copied exactly from the options.
Every answer must be directly supported by the context; set source_page to the N of the passage
that proves it, and explain the answer in one sentence.

## Request
{question}

## Context
{context}
