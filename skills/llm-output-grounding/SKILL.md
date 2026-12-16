---
name: llm-output-grounding
description: Use when a model's output will drive a business decision, or the output contains identifiers such as part numbers, prices, customer IDs, or amounts. Use it to check that every identifier in the output comes from a tool result in the same run. Do not use it for free-form prose that nobody acts on.
---

# Ground model output in tool results

## When to use

- The model writes part codes, IDs, prices, or quantities into a structured output.
- A human or another system acts on that output.

## Inputs you need before starting

- The output schema (Pydantic model) and every field that holds free text.
- The tool outputs from the same run, including failed calls.

## Steps

1. Define the output as a Pydantic model. Put every free-text field in the model, not only the structured ones.
2. Extract every identifier-like string from every field. For hyphenated codes, use a pattern that needs at least one letter and one digit.
3. Accept an identifier only if it appears verbatim, case-sensitive, in the output of a successful tool call in the same run.
4. Reject the whole output if one identifier fails. Do not silently drop the identifier, because the surrounding text still implies it.
5. Route a rejected output to the degradation path, and write the field, the reason, and the identifier into the trace.
6. Do not check a value that the model only echoes back. For example, a search tool's echoed query must not count as evidence.

## Verification checklist

- [ ] A code that appears only in a successful tool output is accepted.
- [ ] A code that appears in no tool output is rejected.
- [ ] A code that appears only in a failed tool output is rejected.
- [ ] A prefix of a longer code (for example BP-FJ40 inside BP-FJ40-78) is rejected.
- [ ] A check on a free-text field (findings, notes) is covered by a test, not only the structured fields.
- [ ] One real-model run passes, and the raw output is saved for any failure.

## Pitfalls seen in practice

- A prompt that says "do not invent codes" did not stop the model from writing a code that only appeared in a manual excerpt. The check had to be in code.
- The first version checked only the `part_number` field. The model wrote a code into `findings`, and the check missed it. Check every free-text field.
- A list over its size limit failed the whole schema, and the error did not show the raw output. Record the field path and the size in the error, and save the raw text.

## Evidence

- Task 4.9 and 4.10 in the production-readiness spec: a real technician sample, the code check, and the extension to free-text fields.

## Customer-specific parts

- The identifier format for each customer (part number pattern, customer ID pattern).
- Which tools are the source of truth for each identifier.

## Last reviewed

- Written from the phase-2 project. Review at the next customer.
