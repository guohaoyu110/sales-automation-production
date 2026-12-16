---
name: eval-first-verification
description: Use before writing an evaluation set, a metric, or any accuracy claim for an AI workflow. Use it to fix the expected values from the requirements before running the system, and to report mismatches instead of adjusting expectations. Do not use it for unit tests of pure functions with obvious expected values.
---

# Write expected values before you run the system

## When to use

- You are building an eval set, a metric runner, or a demo report with accuracy numbers.
- A case fails and you feel the expected value might be wrong.

## Inputs you need before starting

- The requirement or acceptance criterion for each case.
- The original labels, if the cases came from an earlier phase, and the rule used to map them.

## Steps

1. Write the expected value for each case from the requirement, not from the system's output. Keep a table with the case ID, the expected value, and the source (requirement number or author note).
2. Run the system only after the table is written and reviewed.
3. If a case fails, decide whether the expected value or the system is wrong. Change the expected value only with a written reason in the table, and only if the requirement supports the change.
4. Report every mismatch by case ID, with the actual value. Do not hide mismatches in an average.
5. Label every number with its mode: real model, rule fallback, or scripted. Do not mix modes in one figure.
6. Do not write a target number in any document until a real run has produced it.

## Verification checklist

- [ ] Every expected value has a source.
- [ ] No expected value was copied from the router or the model output.
- [ ] Each metric shows its N (the number of cases it covers).
- [ ] Mismatches are listed by case ID.
- [ ] The mode (real, rule, scripted) appears next to every figure.
- [ ] Not-applicable metrics say why (for example, no expected tool list).

## Pitfalls seen in practice

- A case labeled as a standard quote was really a multi-part order, and the labeling error was caught only when the metric disagreed. Re-read the case text before trusting its label.
- A default run that disabled the real model made the tool-selection metric measure routing, not tool choice. Say so in the report.
- A set of numbers from a rule fallback was easy to mistake for system accuracy. Put the mode in the title.

## Evidence

- Task 8.2 in the production-readiness spec: expected values approved by the user, one correction (case 11), and the default run labeled as rule extraction.

## Customer-specific parts

- The expected outcomes per scenario, signed off by the customer's business owner.
- The source of each rule (price list, approval thresholds).

## Last reviewed

- Written from the phase-2 project. Review before the first customer eval.
