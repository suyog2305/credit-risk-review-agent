"""Structured-output schemas the LLM must return. Deterministic code validates everything after this."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

PropertyTypeOut = Literal["multifamily", "retail_anchored", "office", "industrial", "hotel", "special_purpose"]
CollateralTypeOut = Literal["raw_land", "land_development", "construction_commercial_multifamily", "improved_property"]
StageOut = Literal["stabilized", "lease_up", "construction", "workout"]


class ClassifyOut(BaseModel):
    property_type: PropertyTypeOut | None = Field(
        None, description="Property type from the loan presentation. null if not stated.")
    collateral_type: CollateralTypeOut | None = Field(
        None, description="Collateral type. Use improved_property unless the documents describe land or construction.")
    stage: StageOut | None = Field(None, description="Credit stage from the loan presentation. null if not stated.")
    guaranty_is_partial_or_limited: bool | None = Field(
        None, description="True if the guaranty is partial, capped or limited. False if it is a full guaranty. null if not stated.")
    guaranty_covers_full_exposure: bool | None = Field(
        None, description="True only if the guaranties together cover the full committed exposure. null if not stated.")
    proposed_judgement_calls: list[str] = Field(
        default_factory=list,
        description="Questions a reviewer must decide that the documents leave open. Do not decide them.")


class CitedValue(BaseModel):
    value: str | float | bool | None = Field(None, description="The figure as a number, Yes/No as true/false, or text. null if not stated.")
    doc: str | None = Field(None, description="Exact document name as shown in the document headers.")
    page: int | None = Field(None, description="Page number where the quote appears, starting at 1.")
    quote: str | None = Field(None, description="The exact text from that page that states the figure, copied verbatim.")


class ExtractOut(BaseModel):
    """One cited value per figure. Field names match LoanFacts. Missing figures are null."""

    commitment: CitedValue = Field(default_factory=CitedValue, description="Loan commitment, $000.")
    outstanding: CitedValue = Field(default_factory=CitedValue, description="Current outstanding balance, $000.")
    total_liens: CitedValue = Field(default_factory=CitedValue, description="Total liens including senior, $000.")
    appraised_value: CitedValue = Field(default_factory=CitedValue, description="Appraised value, $000.")
    nrv: CitedValue = Field(default_factory=CitedValue, description="Net realizable value from the LTV calc form, $000.")
    gross_revenue: CitedValue = Field(default_factory=CitedValue, description="Trailing 12-month gross revenue, $000.")
    vacancy: CitedValue = Field(default_factory=CitedValue, description="Vacancy loss, $000.")
    opex: CitedValue = Field(default_factory=CitedValue, description="Operating expenses, $000.")
    monthly_pi: CitedValue = Field(default_factory=CitedValue, description="Monthly principal and interest, $000.")
    term_yrs: CitedValue = Field(default_factory=CitedValue, description="Loan term in years.")
    amort_yrs: CitedValue = Field(default_factory=CitedValue, description="Amortization in years.")
    guarantor_liquidity: CitedValue = Field(default_factory=CitedValue, description="Verified guarantor liquidity, $000.")
    bank_grade: CitedValue = Field(default_factory=CitedValue, description="Bank risk grade exactly as written, e.g. 4-Acceptable.")
    nonaccrual: CitedValue = Field(default_factory=CitedValue, description="Is the loan on nonaccrual? true/false.")
    declining_or_stale_or_elevated: CitedValue = Field(
        default_factory=CitedValue, description="Declining trend, stale appraisal or elevated risk? true/false.")
    recovery_path: CitedValue = Field(default_factory=CitedValue, description="Is there a recovery path? true/false.")
    recovery_improbable: CitedValue = Field(default_factory=CitedValue, description="Is full recovery improbable? true/false.")
    support_demonstrated: CitedValue = Field(default_factory=CitedValue, description="Is support demonstrated? true/false.")
    on_plan: CitedValue = Field(default_factory=CitedValue, description="Lease-up on plan? true/false.")
    interest_reserve_months: CitedValue = Field(default_factory=CitedValue, description="Interest reserve funded, in months.")
    stabilized_dscr: CitedValue = Field(default_factory=CitedValue, description="Stabilized DSCR from the appraisal pro forma.")


class NarrativeOut(BaseModel):
    overview: str
    financial_performance: str
    collateral_guaranty: str
    policy_exceptions: str
    rating_validation: str
    conclusion: str


class CriticOut(BaseModel):
    notes: list[str] = Field(default_factory=list, description="Tone or coherence problems, one per item. Empty if none.")
