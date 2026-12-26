# 0007 One document reader and a condition language, so tests are config

Date: 2026-12-26. Status: accepted.

## Decision
Almost every test reads a few labelled values from the loan file and compares them. So there is one
runner, `extract_and_check`: the catalogue entry lists the fields (document type and label), the model
reads them with a quote each (step `extract_fields`, prompt `qc_config/prompts/extract_fields_v1.md`), the
citation guardrail drops any quote not on its page, and plain code checks the entry's conditions.

Conditions are a small, safe language in `mqc/engine/conditions.py`: operands `tape.*`, `doc.*`,
`policy.*`, `docs`; operators registered by name (comparisons, tolerances, dates, business days, text).
`applies_when` decides not applicable, `require` decides fail, a requirement can carry its own `when`,
and any missing value gives needs_review, never a pass. Conditions that need no document run first,
so a test that doesn't apply never asks for a file.

## Consequences
98 checklist tests plus one dummy bank test (H30) are catalogue entries. Code exists only for genuinely
new kinds of check (payment-history patterns for G2 and R35, file completeness) and new calculations
(`mqc/engine/compute.py`), each registered by name. The pack loader refuses unknown operators,
calculations, prompts, severities and categories, so a typo can't slip through.
