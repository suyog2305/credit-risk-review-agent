# Golden Test Cases (synthetic, fictional)

All borrowers and numbers are invented. Amounts in $000. Each case becomes `data/synthetic/<case_id>/` with generated PDFs (one per document, figures written so they can be quoted) and a `case.json` holding the ground truth below. `tests/test_golden_cases.py` feeds the ground-truth facts straight into the rules engine (no LLM) and asserts the expected outputs.

Documents to generate per case: Loan Presentation, Promissory Note, Operating Statement (T-12), Rent Roll (summary), Appraisal Excerpt, LTV Calc Form, Guarantor Statement, Title Summary. Case 1 omits nothing; Case 4 omits the operating statement (to test Pass 0 / missing input).

---

## case_01 — Lakeview Suites LLC (hotel, clean pass) → GREEN

| Field | Value |
| --- | --- |
| Property type / recourse / collateral | Hotel / Recourse (full guaranty) / Improved property |
| Stage | stabilized |
| Commitment / outstanding | 18,000 / 17,400 |
| Total liens incl. senior | 18,000 |
| Appraised value / NRV | 28,000 / 21,000 |
| Gross revenue / vacancy / opex | 9,800 / 0 / 7,200 → NOI 2,600 |
| Monthly P&I | 154.1667 → annual DS 1,850 |
| Term / amortization (yrs) | 10 / 25 |
| Guarantor verified liquidity | 9,000 |
| Bank grade | 4-Acceptable |
| Nonaccrual | No |
| Declining trend / stale / elevated | No |

**Expected**
- DSCR 2,600/1,850 = **1.41x** (governing = trailing)
- LTV 18,000/28,000 = **64.3%** vs 70% → PASS
- Supervisory LTV 64.3% vs 85% → PASS
- Governing DSCR 1.41 vs 1.30 → PASS; term 10 vs 10 PASS; amort 25 vs 25 PASS
- Post-distribution DSCR: N/A (recourse); debt yield 2,600/18,000 = 14.4% MONITOR
- exception_count **0**
- Rubric → rule 6 → **"1-4 Pass"**; reviewer selects 4-Acceptable → action **CONCUR**
- Tier **GREEN**; all gates OK

---

## case_02 — Harbor Point Retail LP (anchored retail, criticized) → RED

| Field | Value |
| --- | --- |
| Property type / recourse / collateral | Retail — anchored / **Non-recourse** (guaranty capped at 12,000 vs 30,000 commitment → partial → rule) / Improved property |
| Stage | stabilized |
| Commitment / outstanding | 30,000 / 30,000 |
| Total liens | 30,000 |
| Appraised value / NRV | 45,000 / 43,200 |
| Gross revenue / vacancy / opex | 4,100 / 300 / 1,500 → NOI 2,300 |
| Monthly P&I | 208.3333 → annual DS 2,500 |
| Term / amortization (yrs) | 7 / 30 |
| Guarantor verified liquidity | 18,000 |
| Support demonstrated | Yes |
| Recovery in full improbable | No |
| Bank grade | 4-Acceptable |

**Expected**
- Judgement call: recourse coded Non-recourse, DECIDED_BY_RULE
- DSCR 2,300/2,500 = **0.92x**
- LTV 66.7% vs 60% (non-recourse) → **EXCEPTION (EX-1)**
- Supervisory LTV 66.7% vs 85% → PASS
- DSCR 0.92 vs 1.30 → **EXCEPTION (EX-3)**
- Term 7 vs 10 PASS; amort 30 vs 25 → **EXCEPTION (EX-5)**
- exception_count **3**
- Coverage 43,200/30,000 = **1.44x**; liquidity 18,000/30,000 = **0.60x**
- Rubric: rule 3 not met (1.44 ≥ 1.25, 0.60 ≥ 0.50, support Y) → rule 4 → **6-Special Mention**
- Rating action: 4-Acceptable (7) → 6-Special Mention (10) = **DOWNGRADE 3**
- Findings: EX-1 (M), EX-3 (H, grade ≥ 6), EX-5 (M)
- Tier **RED** (grade ≥ 6, and 3 exceptions)
- Narrative must say downgrade by 3 notches, and state why not Substandard (coverage and liquidity above minimums, support demonstrated)

---

## case_03 — Maple Ridge Apartments LLC (multifamily lease-up) → GREEN, tests STEP 0

| Field | Value |
| --- | --- |
| Property type / recourse / collateral | Multifamily / Recourse / Improved property |
| Stage | **lease_up**, on_plan = Yes, interest reserve 14 months (carried = Yes) |
| Stabilized DSCR (appraisal pro forma) | 1.25 |
| Commitment / outstanding | 20,000 / 19,000 |
| Total liens | 20,000 |
| Appraised value (as stabilized) / NRV | 27,000 / 20,500 |
| Gross revenue / vacancy / opex (trailing, partial lease-up) | 2,300 / 520 / 800 → NOI 980 |
| Monthly P&I | 116.6667 → annual DS 1,400 |
| Term / amortization | 5 / 30 |
| Guarantor verified liquidity | 6,000 |
| Bank grade | 6-Special Mention |
| Declining trend / stale / elevated | No |

**Expected**
- Trailing DSCR 980/1,400 = **0.70x**, but governing = stabilized **1.25x** (STEP 0 conditions met)
- LTV 74.1% vs 80% PASS; DSCR 1.25 vs 1.20 PASS; amort 30 vs 30 PASS; term PASS
- exception_count **0**
- Rubric → **"1-4 Pass"** (no criticized grade for an on-plan lease-up)
- Reviewer selects 4W-Acceptable/Weak (8) vs bank 6-Special Mention (10) → **UPGRADE 2**
- Tier **GREEN**
- Rating validation narrative explains the lease-up basis

**Negative variant case_03b:** same but reserve 6 months (carried = No) → governing DSCR 0.70 → DSCR EXCEPTION; coverage 20,500/20,000 = 1.025 < 1.25 → rule 3 → **7-Substandard**; tier RED.

---

## case_04 — Cedar Court Offices LLC (missing operating statement) → INPUT_NEEDED / BLOCKED

| Field | Value |
| --- | --- |
| Property type / recourse / collateral | Office / Recourse / Improved property |
| Operating statement | **not provided** |
| Commitment / appraised | 12,000 / 16,000 |
| Monthly P&I | 75 → DS 900 |
| Bank grade | 4-Acceptable |

**Expected**
- Pass 0: operating statement is rating-determinative and missing → status **BLOCKED** in the full graph
- Rules engine alone (facts with NOI = None): DSCR None → rubric **INPUT_NEEDED** (not a criticized grade), DSCR test result blank (not EXCEPTION), gate **G-DSCR = BLOCK**
- Rating unchanged by the missing document (evidence gap logged)

---

## Stretch fixture — C&I (only if C&I module is built)
Adj. EBITDA 10,000; unfinanced capex 800; cash taxes 0; distributions 0; scheduled principal 2,000; cash interest 3,000; capital lease P&I 1,200; funded debt 48,000.
Fixed charges 6,200 → DSCR 1.61x; FCCR (10,000 − 800)/6,200 = 1.48x; leverage 4.80x.
