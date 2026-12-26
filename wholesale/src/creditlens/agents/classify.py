"""Classify node: the LLM proposes selectors and open questions; code applies the recourse rule.

The model reports what the documents say about the guaranty. The recourse selector itself is
decided here, using the policy rule (partial or limited guaranty selects Non-recourse unless the
guaranties together cover the full committed exposure). That is recorded as DECIDED_BY_RULE.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from creditlens.agents.audit import audit_entry
from creditlens.agents.extract import render_documents
from creditlens.agents.llm import LLMClient
from creditlens.agents.prompts import CLASSIFY_SYSTEM
from creditlens.agents.schemas import ClassifyOut
from creditlens.models import CollateralType, JudgementCall, PropertyType, Recourse, Selectors, Stage

STAGE_MAP = {s.value: s for s in Stage}


class ClassifyResult(BaseModel):
    selectors: Selectors
    stage: Stage | None = None
    judgement_calls: list[JudgementCall] = Field(default_factory=list)
    audit: dict = Field(default_factory=dict)


def recourse_from_guaranty(partial: bool | None, covers_full: bool | None) -> tuple[Recourse | None, JudgementCall | None]:
    """Apply the recourse selector rule. Returns (selector, judgement call to record)."""
    if partial is None:
        return None, JudgementCall(
            item="Recourse selector",
            decision="Guaranty type not stated in the documents. Reviewer to select.",
            status="OPEN_ESCALATE",
        )
    if not partial:
        return Recourse.RECOURSE, JudgementCall(
            item="Recourse selector", decision="Full guaranty: Recourse.",
            rule="recourse_rule", status="DECIDED_BY_RULE",
        )
    if covers_full is True:
        return Recourse.RECOURSE, JudgementCall(
            item="Recourse selector",
            decision="Partial guaranties together cover the full committed exposure: Recourse.",
            rule="recourse_rule", status="DECIDED_BY_RULE",
        )
    if covers_full is None:
        return None, JudgementCall(
            item="Recourse selector",
            decision="Partial guaranty; coverage of the full exposure not stated. Reviewer to select.",
            status="OPEN_ESCALATE",
        )
    return Recourse.NON_RECOURSE, JudgementCall(
        item="Recourse selector",
        decision="Partial or limited guaranty that does not cover the full exposure: Non-recourse.",
        rule="recourse_rule", status="DECIDED_BY_RULE",
    )


def classify(client: LLMClient, pages: dict[str, list[str]]) -> ClassifyResult:
    out: ClassifyOut = client.structured(ClassifyOut, CLASSIFY_SYSTEM, render_documents(pages))

    calls: list[JudgementCall] = []
    recourse, recourse_call = recourse_from_guaranty(
        out.guaranty_is_partial_or_limited, out.guaranty_covers_full_exposure)
    calls.append(recourse_call)

    if out.property_type is None:
        calls.append(JudgementCall(item="Property type", decision="Not stated. Reviewer to select.",
                                   status="OPEN_ESCALATE"))
    if out.stage is None:
        calls.append(JudgementCall(item="Credit stage", decision="Not stated. Reviewer to select.",
                                   status="OPEN_ESCALATE"))
    # Questions the model raised are open by default. Only the reviewer can close them.
    calls.extend(JudgementCall(item="Model-raised question", decision=text, status="OPEN_ESCALATE")
                 for text in out.proposed_judgement_calls)

    selectors = Selectors(
        property_type=PropertyType(out.property_type) if out.property_type else None,
        recourse=recourse,
        collateral_type=CollateralType(out.collateral_type) if out.collateral_type else None,
    )
    stage = STAGE_MAP.get(out.stage) if out.stage else None
    open_count = sum(call.status == "OPEN_ESCALATE" for call in calls)
    return ClassifyResult(
        selectors=selectors,
        stage=stage,
        judgement_calls=calls,
        audit=audit_entry(
            "classify", client,
            inputs=render_documents(pages),
            summary=f"property={out.property_type}; recourse={recourse}; stage={out.stage}; open_calls={open_count}",
        ),
    )
