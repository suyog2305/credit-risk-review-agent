# Rules Engine Spec (fictional "Example Bank" policy)

All values below are **illustrative**, set for this personal project. Put them in `config/policy.yaml`; code reads them, never hard-codes them. Units: $000 for amounts, ratios as decimals (1.25 = 1.25x), percentages as decimals (0.75 = 75%).

## 1. Grade scale (13 points, ordinal used to count notches)

| Ordinal | Grade | Regulatory class |
| --- | --- | --- |
| 1 | 1-Exceptional | Pass |
| 2 | 2-Strong | Pass |
| 3 | 3S-Average/Strong | Pass |
| 4 | 3-Average | Pass |
| 5 | 3W-Average/Weak | Pass |
| 6 | 4S-Acceptable/Strong | Pass |
| 7 | 4-Acceptable | Pass |
| 8 | 4W-Acceptable/Weak | Pass |
| 9 | 5-Watch | Pass |
| 10 | 6-Special Mention | Criticized |
| 11 | 7-Substandard | Classified |
| 12 | 8-Doubtful | Classified |
| 13 | 9-Loss | Classified |

Notches = difference in ordinal. Example: 4-Acceptable (7) → 6-Special Mention (10) = 3-notch downgrade.

## 2. Rubric parameters

```yaml
rubric:
  dscr_floor: 1.00            # below = potential weakness
  min_collateral_coverage: 1.25
  min_guarantor_liquidity: 0.50   # verified liquidity / commitment
  stabilized_dscr_floor: 1.00 # for lease-up / construction stabilized basis
  reserve_months_required: 12
  max_override_notches: 2
  variance_flag_ratio: 0.05
  variance_flag_pct: 0.025
override_reason_codes: [LEASE-UP-ON-PLAN, INTEREST-RESERVE-FUNDED, IO-BRIDGE,
  IMPROVING-TREND-STABILIZED, STALE-APPRAISAL, CONSTRUCTION-IN-PROGRESS]
```

## 3. Property-type grid (selectors: property_type × recourse)

| Property type | Recourse max LTV | Recourse min DSCR | Non-recourse max LTV | Non-recourse min DSCR | Max term (yrs) | Max amort (yrs) | Benchmark only? |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Multifamily | 0.80 | 1.20 | 0.65 | 1.30 | 10 | 30 | no |
| Retail — anchored | 0.75 | 1.20 | 0.60 | 1.30 | 10 | 25 | no |
| Office | 0.75 | 1.20 | 0.60 | 1.30 | 10 | 25 | no |
| Industrial | 0.75 | 1.20 | 0.65 | 1.30 | 10 | 30 | no |
| Hotel | 0.70 | 1.30 | 0.60 | 1.40 | 10 | 25 | no |
| Special purpose | 0.70 | 1.30 | 0.60 | 1.40 | 10 | 25 | **yes** (breach = MONITOR) |

**Recourse selector rule:** if guaranties are partial or limited, select Non-recourse unless the guaranties together cover the full committed exposure. Record this as a judgement call "DECIDED_BY_RULE".

## 4. Supervisory LTV (selector: collateral_type) — public interagency limits

| Collateral type | Max LTV |
| --- | --- |
| Raw land | 0.65 |
| Land development | 0.75 |
| Construction — commercial / multifamily | 0.80 |
| Improved property | 0.85 |

Basis: total credit secured by the property including senior liens (`total_liens`) ÷ appraised value.

## 5. Reportable exceptions (the only source of findings)

| ID | Exception | Default severity |
| --- | --- | --- |
| EX-1 | LTV exceeds property-type maximum | M |
| EX-2 | LTV exceeds supervisory limit | H |
| EX-3 | DSCR below property-type minimum | H if reviewer grade ≥ 6, else M |
| EX-4 | Term exceeds maximum | M |
| EX-5 | Amortization exceeds maximum | M |
| EX-6 | Guaranty does not meet policy | M |
| EX-7 | Statement quality below policy | L |
| EX-8 | Rating process: coding conflict or exception not identified by the bank | M |

Never findings: MONITOR items, post-distribution DSCR guideline, HVCRE classification, title/survey/insurance technical items, document requests (these go to the follow-up log).

Severity meaning: **H** drives or supports a criticized grade or downgrade; **M** well-defined weakness that is offset; **L** documentation/monitoring gap (a cured issue is L).

## 6. Ratios (`rules/ratios.py`)

| Ratio | Formula |
| --- | --- |
| Trailing DSCR | NOI ÷ annual debt service |
| Governing DSCR | see STEP 0 |
| LTV | commitment ÷ appraised value (never outstanding, never discounted value) |
| Supervisory LTV | total_liens ÷ appraised value |
| Collateral coverage | NRV ÷ commitment (NRV from the LTV calc form) |
| Guarantor liquidity | verified liquidity ÷ commitment |
| Debt yield | NOI ÷ commitment |
| NOI | gross revenue − vacancy − operating expenses (operating basis, never tax-return net) |
| Annual debt service | contractual monthly P&I × 12 (always populated) |

Division by zero or missing input → `None`, never 0.

## 7. Section 5 policy tests (`rules/section5.py`)

| Test | Pass condition | Fail result |
| --- | --- | --- |
| LTV vs property max | ltv ≤ limit | EXCEPTION (EX-1) |
| Supervisory LTV | sup_ltv ≤ limit | EXCEPTION (EX-2) |
| Governing DSCR vs min | dscr ≥ limit | EXCEPTION (EX-3); MONITOR if benchmark-only row |
| Term vs max | term ≤ max + 0.08 yr | EXCEPTION (EX-4) |
| Amortization vs max | amort ≤ max | EXCEPTION (EX-5) |
| Post-distribution DSCR | only if Non-recourse; ≥ 1.10 | MEETS / BELOW GUIDELINE (never exception); N/A if recourse |
| Debt yield | — | always MONITOR |

Blank actual → result `""` (not run). Blank governing DSCR must **not** produce an EXCEPTION; it raises gate G-DSCR instead.
`exception_count` = number of EXCEPTION results.

## 8. Rating rubric (`rules/rubric.py`)

**STEP 0 — governing DSCR by stage**
- `stabilized` / `workout` → trailing DSCR.
- `lease_up` / `construction` → stabilized DSCR **if** on_plan AND carried (reserve months ≥ 12 or IO period ≥ 12) AND stabilized DSCR ≥ 1.00; otherwise trailing DSCR.

**STEP 2 — decision table (stop at first match; DSCR = governing)**

| # | Condition | Grade |
| --- | --- | --- |
| 1 | nonaccrual AND NOT recovery_path | 9-Loss |
| 2 | DSCR < 1.00 AND recovery_improbable | 8-Doubtful |
| 3 | DSCR < 1.00 AND NOT (coverage ≥ 1.25 AND liquidity ≥ 0.50 AND support_demonstrated) | 7-Substandard |
| 4 | DSCR < 1.00 | 6-Special Mention |
| 5 | declining_trend_or_stale_or_elevated | 5-Watch |
| 6 | otherwise | "1-4 Pass" (reviewer picks notch 1 to 4W) |

**Input-needed rule:** if governing DSCR is `None`, or a yes/no input required by the live branch is `None` (recovery_path if nonaccrual; recovery_improbable and support_demonstrated if DSCR < 1.00; declining flag if DSCR ≥ 1.00), return `INPUT_NEEDED`. Never treat blank as 0.

**Override check:** reviewer grade vs baseline. If baseline is "1-4 Pass", any grade with ordinal 1–8 = 0 notches. Departure > 2 notches → `CAP`; departure without reason code → `REASON`; else `OK`.

**Rating action:** compare bank grade vs reviewer grade ordinal → `CONCUR`, `DOWNGRADE n`, `UPGRADE n`. The narrative must state the same action.

## 9. Verification tier (`rules/tier.py`)

```
RED   if reviewer ordinal ≥ 10 OR exception_count ≥ 2 OR count(H) ≥ 2
AMBER if reviewer grade = 5-Watch OR count(H) = 1 OR count(M) ≥ 2 OR exception_count = 1
GREEN otherwise
```
Reviewer depth: GREEN 15–25 min spot-check; AMBER re-perform ratios and tests; RED re-perform rating, all calculations and citations.

## 10. Integrity gates (`rules/gates.py`) — each returns OK / BLOCK / FIX

| ID | Gate | Fails when |
| --- | --- | --- |
| G-SEL | Selectors set | any selector blank → BLOCK |
| G-EXP | Exposure integrity | outstanding > commitment → FIX |
| G-DS | Debt service populated | any period with revenue has no debt service → BLOCK |
| G-DSCR | Governing DSCR present | governing DSCR None → BLOCK |
| G-CIT | Citations | any populated field without verified citation → FIX |
| G-SUP | Supervisory basis | total_liens < commitment → FIX |
| G-RATE | Rating string | reviewer grade not on the scale → FIX |
| G-OVR | Override control | override check ≠ OK → FIX |
| G-ACT | Rating action consistent | narrative says "concur" but action is downgrade/upgrade → FIX |
| G-NAR | Narratives complete | any required narrative section empty → BLOCK |
| G-STAGE | Stage evidence | lease_up/construction with on_plan/carried/stabilized_dscr missing → BLOCK |

`open_gates` = count not OK. Status can be FINAL only when `open_gates == 0` and a human approved.

## 11. Narrative sections (LLM, from computed facts only)
Overview · Financial performance · Collateral & guaranty · Policy exceptions · Rating validation (opens with property type, its basis, and the governing test) · Conclusion (relationship & exposure; weakness; offsetting support; Substandard-vs-Special-Mention boundary; recommended actions).
Rules: lead sentence + bullets; numbers must equal computed values; grade stated once (in Conclusion); no words "tier", "gate", "rubric", "rule"; no dashes.
