"""QA critic (architecture node 8): deterministic checks plus an LLM tone review.

Gates produced here:
- G-NAR  (spec)  every required section is non-empty                    -> BLOCK
- G-ACT  (spec)  narrative action words agree with the rating action    -> FIX
- G-NUM  (added) every number in the narrative appears in the facts      -> FIX
- G-LANG (added) no tier, gate, rubric or rule wording; no em or en dashes -> FIX
- G-GRADE (added) the reviewer grade appears once, in the conclusion      -> FIX

G-NUM, G-LANG and G-GRADE are not in the spec's gate table. They enforce the architecture's
section 5 guardrails (numbers, banned terms, grade stated once), so they are named here
explicitly. The LLM critic's notes are advisory and never set a gate.
"""

from __future__ import annotations

import re

from creditlens.agents.llm import LLMClient
from creditlens.agents.narrate import SECTIONS
from creditlens.agents.prompts import CRITIC_SYSTEM
from creditlens.agents.schemas import CriticOut
from creditlens.models import GateResult, RulesResults
from creditlens.rules.policy import grade_scale

BANNED_WORDS = re.compile(r"\b(tiers?|gates?|rubrics?|rules?|step\s*0)\b", re.IGNORECASE)
DASHES = re.compile("[\u2013\u2014]")
NUMBER = re.compile(r"(?<![A-Za-z0-9.])-?\d[\d,]*(?:\.\d+)?")


def _gate(gid: str, name: str, status: str, message: str = "") -> GateResult:
    return GateResult(id=gid, name=name, status=status, message=message)


def _numbers_in(obj, out: set[float]) -> None:
    """Collect every number in the facts JSON, as printed and as a percentage."""
    if isinstance(obj, bool) or obj is None:
        return
    if isinstance(obj, (int, float)):
        out.add(float(obj))
    elif isinstance(obj, dict):
        for value in obj.values():
            _numbers_in(value, out)
    elif isinstance(obj, list):
        for value in obj:
            _numbers_in(value, out)


def _allowed_forms(facts: dict) -> list[float]:
    raw: set[float] = set()
    _numbers_in(facts, raw)
    forms: set[float] = set()
    for x in raw:
        for base in (x, 100 * x):
            for digits in (0, 1, 2):
                forms.add(round(base, digits))
    return sorted(forms)


def _number_ok(value: float, allowed: list[float]) -> bool:
    return any(abs(value - a) < 1e-6 for a in allowed)


def narrative_gates(narrative: dict[str, str], results: RulesResults, facts: dict) -> list[GateResult]:
    gates: list[GateResult] = []
    text_by_section = {name: narrative.get(name, "") for name in SECTIONS}
    full_text = " ".join(text_by_section.values())

    # G-NAR: every required section must be present
    empty = [name for name, text in text_by_section.items() if not text.strip()]
    gates.append(_gate("G-NAR", "Narratives complete", "BLOCK" if empty else "OK",
                       f"empty: {', '.join(empty)}" if empty else ""))

    # G-ACT: the words used must match the rating action
    action = results.rating_action or ""
    lowered = full_text.lower()
    mismatch = None
    if action == "CONCUR" and re.search(r"downgrad|upgrad", lowered):
        mismatch = "narrative mentions a downgrade or upgrade but the action is CONCUR"
    elif action.startswith("DOWNGRADE") and ("concur" in lowered or "upgrad" in lowered):
        mismatch = "narrative contradicts a DOWNGRADE action"
    elif action.startswith("UPGRADE") and ("concur" in lowered or "downgrad" in lowered):
        mismatch = "narrative contradicts an UPGRADE action"
    gates.append(_gate("G-ACT", "Rating action consistent", "FIX" if mismatch else "OK", mismatch or ""))

    # G-NUM: every number in the narrative must appear in the facts (after removing grade labels)
    scrubbed = full_text
    for row in sorted(grade_scale(), key=lambda r: -len(r["grade"])):
        scrubbed = scrubbed.replace(row["grade"], " ")
    scrubbed = scrubbed.replace("1-4 Pass", " ")
    allowed = _allowed_forms(facts)
    stray = []
    for token in NUMBER.findall(scrubbed):
        value = float(token.replace(",", ""))
        if not _number_ok(value, allowed):
            stray.append(token)
    gates.append(_gate("G-NUM", "Numbers match the facts", "FIX" if stray else "OK",
                       f"not in facts: {', '.join(sorted(set(stray)))}" if stray else ""))

    # G-LANG: no internal vocabulary, no em or en dashes
    banned = sorted({m.lower() for m in BANNED_WORDS.findall(full_text)})
    dashes = bool(DASHES.search(full_text))
    lang_problems = []
    if banned:
        lang_problems.append(f"internal terms: {', '.join(banned)}")
    if dashes:
        lang_problems.append("em or en dash used")
    gates.append(_gate("G-LANG", "Client-facing language", "FIX" if lang_problems else "OK",
                       "; ".join(lang_problems)))

    # G-GRADE: the reviewer grade appears once, in the conclusion
    if results.reviewer_grade:
        pattern = re.compile(rf"(?<![\w/]){re.escape(results.reviewer_grade)}(?![\w/])")
        in_conclusion = len(pattern.findall(text_by_section["conclusion"]))
        elsewhere = sum(len(pattern.findall(text)) for name, text in text_by_section.items() if name != "conclusion")
        ok = in_conclusion == 1 and elsewhere == 0
        gates.append(_gate("G-GRADE", "Grade stated once, in the conclusion", "OK" if ok else "FIX",
                           "" if ok else f"conclusion x{in_conclusion}, elsewhere x{elsewhere}"))
    else:
        gates.append(_gate("G-GRADE", "Grade stated once, in the conclusion", "OK", "no reviewer grade yet"))

    return gates


def llm_critic(client: LLMClient, narrative: dict[str, str]) -> list[str]:
    """Advisory tone and coherence notes. Never sets a gate."""
    body = "\n\n".join(f"{name.upper()}:\n{narrative.get(name, '')}" for name in SECTIONS)
    return client.structured(CriticOut, CRITIC_SYSTEM, body).notes
