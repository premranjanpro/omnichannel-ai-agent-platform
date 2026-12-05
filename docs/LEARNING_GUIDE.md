# Practical Learning Guide

For every experiment, use this loop:

1. State the question/problem.
2. Draw the execution flow.
3. Implement the smallest working version.
4. Run it with a realistic sample.
5. Inspect inputs, outputs, logs and intermediate state.
6. Change one variable and compare behaviour.
7. Add a failing/edge-case test.
8. Write what was learned and what remains uncertain.

## Example: compare lexical and embedding retrieval

Ask these questions against the included school prospectus:
- "What is the Class 2 admission fee?"
- "How much do I pay to enroll a second-standard child?"
- "What time does school finish?"
- "Does the document mention transport charges?"

Record:
- expected source chunk
- retrieved chunk(s)
- retrieval method
- score
- whether answer is supported
- whether the system correctly says information is missing

Do not judge RAG only by whether the final LLM answer sounds fluent. Inspect retrieval evidence separately.
