---
name: data-consistency-audit
description: Use before a demo, an eval, or a data import when a dataset has derived fields (counts, totals, averages, tiers) or references between tables. Use it to recompute derived fields from their source lists and to check that every reference resolves. Do not use it to clean raw input data that the business owner has not approved for change.
---

# Audit derived fields and references in a dataset

## When to use

- A customer or mock dataset has summary fields that should match a detail list.
- A table refers to another table by ID, and an import will enforce that reference.

## Inputs you need before starting

- The raw detail lists (orders, items, parts).
- The business rules that derive the summary fields (thresholds, tier boundaries).

## Steps

1. List every derived field: order counts, cumulative totals, averages, tiers.
2. Recompute each derived field from its detail list, using the rounding rule the business uses.
3. Compare the recomputed value with the stored value. Record every mismatch with the record ID.
4. Fix derived fields from their source. Keep the raw detail data unchanged. Say which fields changed.
5. Recompute tiers from the thresholds, and list the records whose tier changed. The change affects prices, so the business owner should confirm it.
6. Check every reference (for example, every part number in an order item) against the master table. List unresolved references. Do not invent the missing master rows without approval.
7. Update tests that asserted the old values, and name each one in the report.
8. Re-import and compare row counts with the expected counts.

## Verification checklist

- [ ] Every derived field equals its recomputed value.
- [ ] Tier boundaries match the thresholds.
- [ ] Every reference resolves, or the unresolved list is reported.
- [ ] The raw detail data is unchanged (diff shows only derived fields).
- [ ] Row counts after import match the source files.

## Pitfalls seen in practice

- Three customers had an order count that disagreed with their order list. The stored totals were also wrong. Recomputing fixed both, and the tier changed for two customers, which changed their discount in later tests.
- Three parts referenced by orders and fitment records were missing from the price list. Foreign keys refused the import. The owner chose to add the parts with approved values.
- An order total did not equal the sum of its items. The total was left unchanged and reported, because the business owner had not decided which one is correct.

## Evidence

- Tasks 2.2, 2.5, and the customer data correction in the phase-2 project.

## Customer-specific parts

- Rounding rules (half-up, two decimals) and tier thresholds for this customer.
- The list of owners who approve changes to derived fields and prices.

## Last reviewed

- Written from the phase-2 project. Review at each data import.
