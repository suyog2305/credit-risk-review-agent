"""Schemas for every QC pack file. A typo or missing field stops the load with a clear message."""
from __future__ import annotations

from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Severity(_Strict):
    rank: int
    counts_toward_defect_rate: bool
    sends_to_human: bool


class Taxonomy(_Strict):
    severities: dict[str, Severity]
    categories: dict[str, list[str]]


class PolicyVersion(_Strict):
    version: str
    effective_from: date
    effective_to: date | None = None
    values: dict[str, Any]


class Policy(_Strict):
    name: str
    versions: list[PolicyVersion] = Field(min_length=1)

    @model_validator(mode="after")
    def _no_overlap(self):
        _check_no_overlap([(v.version, v.effective_from, v.effective_to) for v in self.versions],
                          f"policy '{self.name}'")
        return self


class TestEntry(_Strict):
    id: str
    version: int = 1
    question: str
    type: Literal["rule", "judgment"]
    severity: str
    category: str
    subcategory: str
    audit_types: list[str] = Field(min_length=1)
    effective_from: date
    effective_to: date | None = None
    inputs: list[str] = []
    check: str | None = None          # rule tests: registered check name
    params: dict[str, Any] = {}
    tape_only: bool = False           # rule test that needs only tape data (can scan the whole population)
    runner: str | None = None         # judgment tests: registered runner name
    prompt_version: str | None = None

    @model_validator(mode="after")
    def _by_type(self):
        # type (rule or judgment) is how the checklist classes the test; how it runs is check or runner
        if not (self.check or self.runner):
            raise ValueError(f"{self.id}: a test needs 'check' (tape data) or 'runner' (documents)")
        if self.check and self.runner:
            raise ValueError(f"{self.id}: give 'check' or 'runner', not both")
        return self


class Catalogue(_Strict):
    segment: str
    tests: list[TestEntry]


class Predicate(_Strict):
    field: str
    op: str
    value: Any = None


class SampleRule(_Strict):
    name: str
    segments: list[str] | None = None
    when: list[Predicate] = Field(min_length=1)
    sort_by: str
    sort_desc: bool = True
    max_picks: int | None = None     # ceiling for this reason (any strategy)
    floor: int | None = None         # floor_then_risk: overrides the default floor for this reason
    template: str


class SizeCalculator(_Strict):
    confidence: float
    margin: float
    expected_defect_rate: float


class Baseline(_Strict):
    stratify_by: str
    template: str


class Replacement(_Strict):
    enabled: bool = False
    template: str


class Strategy(_Strict):
    name: str = "first_match"        # registered sample strategy: first_match | floor_then_risk | ...
    floor_per_reason: int = 0        # floor_then_risk: loans guaranteed to each reason that has candidates
    baseline_floor: int = 0          # floor_then_risk: random baseline loans guaranteed before risk fill


class SamplingConfig(_Strict):
    version: str
    target_size: int = Field(gt=0)
    seed: int
    strategy: Strategy = Strategy()
    size_calculator: SizeCalculator | None = None
    review_scope: dict[str, str]
    rules: list[SampleRule]
    baseline: Baseline
    replacement: Replacement | None = None


class Timelines(_Strict):
    results_due_days: int
    cycle_due_days: int
    response_due_business_days: int


class DefectRate(_Strict):
    target_net_pct: float


class AuditType(_Strict):
    name: str
    version: str
    description: str
    segments: list[str]
    catalogues: list[str]
    sampling: str
    population_scan: bool = False
    timelines: Timelines
    defect_rate: DefectRate


class RatingGrade(_Strict):
    code: int
    name: str


class RatingRule(_Strict):
    name: str
    failed_tests: list[str]
    at_least: int


class RatingTable(_Strict):
    scale: list[RatingGrade]
    rules: list[RatingRule]


class MemoSection(_Strict):
    key: str
    title: str


class QuestionnaireItem(_Strict):
    question: str
    tests: list[str]


class MemoTemplate(_Strict):
    prompt_version: str
    sections: list[MemoSection]
    collateral_questionnaire: list[QuestionnaireItem]


class PackManifest(_Strict):
    name: str
    version: str
    taxonomy: str
    policy: str
    audit_types: list[str]
    rating_table: str | None = None
    memo_template: str | None = None


def _check_no_overlap(spans: list[tuple[str, date, date | None]], what: str) -> None:
    spans = sorted(spans, key=lambda s: s[1])
    for (a, _, a_to), (b, b_from, _) in zip(spans, spans[1:]):
        if a_to is None or a_to >= b_from:
            raise ValueError(f"{what}: versions {a} and {b} overlap in their effective dates")
