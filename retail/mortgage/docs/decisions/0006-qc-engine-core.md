# 0006 QC engine core: changes land as data, not code

Date: 2026-12-26. Status: accepted.

## Decision
The QC engine (sample selection, rules engine, judgment runners, findings store) has a fixed core.
Everything a bank's SOP changes lives in a QC pack under `qc_config/`:

| Change | Where it lands |
| --- | --- |
| Threshold, tolerance, rating floor | `policy.yaml`, a new version with an effective date |
| New rule test | `catalogue/*.yaml` entry; a new check is a function registered by name |
| New judgment test or instruction | catalogue entry + versioned prompt |
| Sample rule, cut-off, size, reason wording | `sampling/*.yaml` |
| Audit type (pre-funding, HMDA, TRID) | `audit_types/*.yaml` |
| Severity, category, defect taxonomy | `taxonomy.yaml` |

## How the core holds the line
- Registries (`mqc/engine/registry.py`) for checks, derived facts, sample predicates, judgment runners
  and population sources. Config names them; the core looks them up.
- Every pack file is validated on load (strict schemas, cross-references, no overlapping versions).
- Each cycle stores the pack fingerprint, policy version and sampling version, so a review can be
  re-run and explained after the rules change.
- The findings store is append-only (SQLite triggers refuse UPDATE and DELETE). Overrides, cures
  and rebuttals are new decision rows; net defect rates read the latest decision.
- A failing or broken check never passes a loan: it becomes needs_review.
- Shared contract tests run against every registered check.

## Consequences
New loan types and audit types are new pack files. Code changes are needed only for a genuinely new
kind of check or a new source system, and both are one registered plug-in.
