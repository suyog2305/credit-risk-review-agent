"""Shared Pydantic models: the single state object passed between graph nodes.

Rule enforcement lives here where it can be enforced by the type system:
- every extracted figure is an ExtractedField that must carry a Citation,
  or a reason_if_missing ("Not stated"). Never a silent default (rules 1 and 2).
- amounts are $000, ratios are decimals (see docs/rules-engine-spec.md).
"""

from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field, model_validator


# ---------- Selectors and stage (dropdown inputs, never typed by the LLM) ----------

class PropertyType(str, Enum):
    MULTIFAMILY = "multifamily"
    RETAIL_ANCHORED = "retail_anchored"
    OFFICE = "office"
    INDUSTRIAL = "industrial"
    HOTEL = "hotel"
    SPECIAL_PURPOSE = "special_purpose"


class Recourse(str, Enum):
    RECOURSE = "recourse"
    NON_RECOURSE = "non_recourse"


class CollateralType(str, Enum):
    RAW_LAND = "raw_land"
    LAND_DEVELOPMENT = "land_development"
    CONSTRUCTION_COMMERCIAL_MULTIFAMILY = "construction_commercial_multifamily"
    IMPROVED_PROPERTY = "improved_property"


class Stage(str, Enum):
    STABILIZED = "stabilized"
    LEASE_UP = "lease_up"
    CONSTRUCTION = "construction"
    WORKOUT = "workout"


class Selectors(BaseModel):
    property_type: PropertyType | None = None
    recourse: Recourse | None = None
    collateral_type: CollateralType | None = None


class StageInputs(BaseModel):
    stage: Stage | None = None
    on_plan: bool | None = None
    carried: bool | None = None           # reserve months >= 12 or IO period >= 12
    stabilized_dscr: float | None = None  # from the appraisal pro forma


# ---------- Evidence: citations and extracted fields ----------

class Citation(BaseModel):
    doc: str
    page: int = Field(ge=1)
    quote: str = Field(min_length=1)      # verbatim text found on that page


class ExtractedField(BaseModel):
    """One figure from a document. Either cited, or explicitly missing."""

    value: float | str | bool | None = None
    citation: Citation | None = None
    reason_if_missing: str | None = None  # e.g. "Not stated"

    @model_validator(mode="after")
    def _cited_or_missing(self) -> "ExtractedField":
        if self.value is not None and self.citation is None:
            raise ValueError("a populated field must carry a citation (rule 1)")
        if self.value is None and self.reason_if_missing is None:
            raise ValueError('a missing field needs reason_if_missing, e.g. "Not stated" (rule 2)')
        return self


class LoanFacts(BaseModel):
    """All extracted figures for one borrower. Units: $000 for amounts."""

    commitment: ExtractedField
    outstanding: ExtractedField
    total_liens: ExtractedField
    appraised_value: ExtractedField
    nrv: ExtractedField                    # from the LTV calc form
    gross_revenue: ExtractedField
    vacancy: ExtractedField
    opex: ExtractedField
    monthly_pi: ExtractedField
    term_yrs: ExtractedField
    amort_yrs: ExtractedField
    guarantor_liquidity: ExtractedField
    bank_grade: ExtractedField
    nonaccrual: ExtractedField
    declining_or_stale_or_elevated: ExtractedField
    recovery_path: ExtractedField          # needed only if nonaccrual
    recovery_improbable: ExtractedField    # needed only if DSCR < 1.00
    support_demonstrated: ExtractedField   # needed only if DSCR < 1.00
    # Stage evidence. Cited like every other figure; StageInputs is derived from these in code.
    # Optional with a "Not stated" default, so stabilized deals do not need them.
    on_plan: ExtractedField = Field(default_factory=lambda: ExtractedField(reason_if_missing="Not stated"))
    interest_reserve_months: ExtractedField = Field(
        default_factory=lambda: ExtractedField(reason_if_missing="Not stated"))
    stabilized_dscr: ExtractedField = Field(default_factory=lambda: ExtractedField(reason_if_missing="Not stated"))


class JudgementCall(BaseModel):
    item: str
    decision: str
    rule: str | None = None
    status: Literal["DECIDED_BY_RULE", "OPEN_ESCALATE", "DECIDED_BY_REVIEWER"]


class ReviewerDecision(BaseModel):
    reviewer: str
    grade: str                             # must be on the grade scale (gate G-RATE)
    reason_code: str | None = None         # required if override departs from baseline
    approved: bool = False


class Ratios(BaseModel):
    """Deterministic ratios. None means blank input or zero denominator, never 0."""

    noi: float | None = None
    annual_debt_service: float | None = None
    trailing_dscr: float | None = None
    governing_dscr: float | None = None
    governing_basis: str = ""
    ltv: float | None = None
    supervisory_ltv: float | None = None
    collateral_coverage: float | None = None
    guarantor_liquidity_ratio: float | None = None
    debt_yield: float | None = None


class SectionTest(BaseModel):
    test: str
    actual: float | None = None
    limit: float | str | None = None
    result: str                            # PASS / EXCEPTION / MONITOR / MEETS / BELOW GUIDELINE / N/A / "" (not run)
    exception_id: str | None = None
    severity: str | None = None
    note: str | None = None


class Finding(BaseModel):
    exception_id: str
    label: str
    severity: Literal["H", "M", "L"] | None
    detail: str


class RubricResult(BaseModel):
    status: Literal["GRADED", "INPUT_NEEDED"]
    baseline_label: str | None = None      # e.g. "6-Special Mention" or "1-4 Pass"
    rule_number: int | None = None         # decision table row that matched (1-6)
    missing_inputs: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class GateResult(BaseModel):
    id: str
    name: str
    status: Literal["OK", "BLOCK", "FIX"]
    message: str


class RulesResults(BaseModel):
    """Output of the deterministic compute step (architecture node 6)."""

    ratios: Ratios
    tests: list[SectionTest]
    exception_count: int
    findings: list[Finding]
    rubric: RubricResult
    reviewer_grade: str | None = None
    reviewer_ordinal: int | None = None
    override_check: str = ""               # OK / CAP / REASON / "" (not run)
    override_notches: int | None = None
    rating_action: str | None = None       # CONCUR / DOWNGRADE n / UPGRADE n
    tier: str | None = None                # GREEN / AMBER / RED
    gates: list[GateResult]
    open_gates: int


class ReviewState(BaseModel):
    """The single object passed between nodes. Grows as the graph runs."""

    case_id: str
    case_dir: str = ""
    status: Literal["RUNNING", "BLOCKED", "ESCALATED", "DRAFT", "FINAL"] = "RUNNING"
    access_log: list[dict] = Field(default_factory=list)
    pages: dict[str, list[str]] = Field(default_factory=dict)    # loaded documents, page texts
    selectors: Selectors | None = None
    stage: StageInputs | None = None
    judgement_calls: list[JudgementCall] = Field(default_factory=list)
    # Extraction working state, used by the retry loop
    raw_extract: dict | None = None                              # latest model answer
    verified: dict[str, ExtractedField] = Field(default_factory=dict)
    pending: dict[str, str] = Field(default_factory=dict)        # field -> failure reason, still unverified
    facts: LoanFacts | None = None
    citation_failures: list[str] = Field(default_factory=list)
    extract_attempts: int = 0
    results: RulesResults | None = None
    proposed_grade: str | None = None                            # draft grade until the reviewer decides
    narrated_grade: str | None = None                            # grade the current narrative was drafted with
    narrative: dict[str, str] = Field(default_factory=dict)
    critic_notes: list[str] = Field(default_factory=list)
    reviewer: ReviewerDecision | None = None
    audit: list[dict] = Field(default_factory=list)
