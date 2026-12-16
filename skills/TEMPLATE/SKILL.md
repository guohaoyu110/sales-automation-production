---
name: replace-with-lowercase-hyphen-name
description: Use when <the situation that should trigger this skill, in one or two sentences, with the concrete signals: file names, tool names, error messages, or customer-specific words>. Do not use for <the nearby cases that look similar but need a different approach>.
---

# <Title>

## When to use

- The trigger, in concrete terms.
- The evidence that the trigger has happened (a test failure, a customer request, a data file).

## Inputs you need before starting

- The files, IDs, or data this procedure reads.
- The requirement or acceptance criterion it must satisfy.

## Steps

1. First step, with the command or file to run.
2. Second step.
3. Third step. State what a correct result looks like.

## Verification checklist

- [ ] The check that proves the result is correct, not just that the code runs.
- [ ] The check that proves nothing else changed (for example, the existing test suite passes with warnings as errors).
- [ ] The check that no secret or local data leaks into committed files.

## Pitfalls seen in practice

- What went wrong, the symptom, and the fix. One item per real incident.

## Evidence

- Where this was learned: test name, task ID, commit, or report section. A skill without evidence is an opinion, so label it as one.

## Customer-specific parts (fill in for each new customer)

- Pricing rules, thresholds, and data sources that change per customer.
- Owner of each rule and the date it was confirmed.

## Last reviewed

- Date and reviewer.
