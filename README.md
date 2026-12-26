# CreditLens

A personal, open learning project: agentic AI for credit quality control and credit risk
review, built on a fictional bank with synthetic data only. No real borrower, bank or
employer data is used anywhere in this repository.

## Design principles

- **Source-grounded:** every figure and finding traces to a page of a supporting document.
- **Rules decide, AI drafts:** plain code does the maths and the pass/fail calls; models read,
  quote and draft.
- **Human in the loop:** no rating, finding or memo is released without reviewer sign-off.
- **Auditable:** every tool call and model step goes to an append-only audit log; prompts,
  versions and test results are tracked in git.

## Structure

One platform, split into two books. Each loan type lives in its own folder and reuses the same
pipeline, tool, guardrail, security and governance patterns.

```
retail/                     consumer lending QC
  mortgage/                 built: agentic mortgage QC (see its README)
  auto/                     placeholder, to be built
  (home equity, credit cards, personal loans: planned)
wholesale/                  commercial credit review
  (owner-occupied CRE, non-owner-occupied CRE, multifamily,
   construction and land development, hospitality, C&I: planned)
```

## Status

- **Retail / mortgage:** built. Medallion data pipeline over a mock loan system and document
  store, three read-only MCP tools, a configurable 13-step QC engine with sampling, ratings and
  memo drafting, an income-check agent with a citation guardrail, a test bench, and scripted
  Azure demo infrastructure with a cost cap. Runs offline on a mock model by default.
- **Retail / auto:** placeholder.
- **Wholesale:** the earlier document-review MVP (credit storyline, rated line sheet, QA/QC
  check) moves in next, then gets the enterprise upgrade.

## Quick start (mortgage)

```bash
cd retail/mortgage
pip install -e ".[dev]"
python -m pytest
```
