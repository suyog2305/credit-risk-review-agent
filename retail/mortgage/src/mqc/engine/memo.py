"""Memo, rating rationale and collateral questionnaire, drafted from the findings store only.

- The suggested rating is plain code: qc_config/rating_table.yaml plus the policy floor.
- The model (step draft_memo) writes sentences, each tagged with the finding IDs it rests on.
- Guardrail: a sentence that cites no finding, cites one not on this loan, or states a figure that isn't in
  its findings is removed and logged. L1's edits are a new memo version beside the draft.
"""
from __future__ import annotations

import json
import re

import yaml

_NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")


def _load(engine, name):
    return yaml.safe_load((engine.pack.root / name).read_text())


def suggested_rating(engine, facts: dict, failed_tests: set[str], policy: dict) -> tuple[int, str, list[str]]:
    table = _load(engine, "rating_table.yaml")
    names = {s["code"]: s["name"] for s in table["scale"]}
    reasons = []
    current = int(facts.get("risk_rating_code") or 1)
    best = current
    dpd = int(facts.get("dpd") or 0)
    for b in policy.get("delinquency_buckets", []):
        if dpd >= b["dpd_from"] and (b["dpd_to"] is None or dpd <= b["dpd_to"]) and b["rating_floor_code"] > best:
            best = b["rating_floor_code"]
            reasons.append(f"policy floor for {b['bucket']} is {names[best]}")
    for rule in table["rules"]:
        if failed_tests & set(rule["failed_tests"]) and rule["at_least"] > best:
            best = rule["at_least"]
            reasons.append(f"{rule['name']} ({', '.join(sorted(failed_tests & set(rule['failed_tests'])))})")
    return best, names[best], reasons


def questionnaire(template: dict, results: list[dict]) -> list[dict]:
    by_test = {r["test_id"]: r for r in results}
    out = []
    for q in template["collateral_questionnaire"]:
        hits = [by_test[t] for t in q["tests"] if t in by_test and by_test[t]["outcome"] != "not_applicable"]
        if not hits:
            out.append({"question": q["question"], "answer": "Not applicable", "finding_ids": []})
            continue
        bad = [h for h in hits if h["outcome"] in ("fail", "needs_review")]
        ans = ("No: " + "; ".join(f"{h['test_id']} {h['message']}" for h in bad)) if bad else \
            "Yes (" + ", ".join(h["test_id"] for h in hits) + " passed)"
        out.append({"question": q["question"], "answer": ans, "finding_ids": [h["result_id"] for h in hits]})
    return out


def guard(sections: dict, findings: dict[str, dict], allowed_text: str) -> tuple[dict, list[dict]]:
    """Keeps a sentence only if it cites findings of this loan and every figure in it is in those findings."""
    kept, removed = {}, []
    for key, sentences in sections.items():
        kept[key] = []
        for s in sentences:
            ids = s.get("finding_ids") or []
            cited = [findings[i] for i in ids if i in findings]
            why = None
            if not ids:
                why = "cites no finding"
            elif len(cited) != len(ids):
                why = "cites a finding that is not on this loan"
            else:
                evidence = allowed_text + " " + " ".join(
                    f"{f['message']} {json.dumps(f['values'], default=str)} {f['test_id']}" for f in cited)
                ev = evidence.replace(",", "")
                missing = [n for n in _NUM.findall(s["text"]) if n.replace(",", "") not in ev]
                if missing:
                    why = f"states figures not in its findings: {', '.join(missing)}"
            if why:
                removed.append({"section": key, "text": s["text"], "reason": why})
            else:
                kept[key].append(s)
    return kept, removed


def draft(engine, review_id: str) -> str:
    rv = engine.store.q("SELECT * FROM review WHERE review_id = ?", review_id)[0]
    cyc = engine.store.cycle(rv["cycle_id"])
    from datetime import date
    review_date = date.fromisoformat(cyc["review_date"])
    policy = engine.pack.policy_for(review_date).values
    facts = engine.facts(review_date)[rv["loan_id"]]
    results = engine.store.q("SELECT * FROM test_result WHERE review_id = ? ORDER BY test_id", review_id)
    for r in results:
        r["values"] = json.loads(r.pop("values_json") or "{}")
    effective = engine.store.effective_outcomes(rv["cycle_id"])
    for r in results:
        r["outcome"] = effective.get(r["result_id"], r["outcome"])
    findings = {r["result_id"]: r for r in results}
    failed = {r["test_id"] for r in results if r["outcome"] == "fail"}
    code, name, reasons = suggested_rating(engine, facts, failed, policy)
    template = _load(engine, "memo_template.yaml")
    q = questionnaire(template, results)
    loan = {"loan_id": rv["loan_id"], "segment": rv["segment"], "sample_reason": rv["sample_reason"],
            "current_rating": facts.get("risk_rating_name"), "suggested_rating": name, "rating_reasons": reasons}
    compact = [{"id": r["result_id"], "test_id": r["test_id"], "outcome": r["outcome"], "severity": r["severity"],
                "message": r["message"]} for r in results if r["outcome"] != "not_applicable"]
    env = engine.judgment_env
    if env is None:
        raise RuntimeError("the memo drafter needs the model router; build the engine with connected_engine")
    schema = {"type": "object", "properties": {"sections": {"type": "object", "additionalProperties": {
        "type": "array", "items": {"type": "object", "properties": {
            "text": {"type": "string"}, "finding_ids": {"type": "array", "items": {"type": "string"}}},
            "required": ["text", "finding_ids"], "additionalProperties": False}}}},
        "required": ["sections"], "additionalProperties": False}
    res = env.router.ask("draft_memo", system=env.prompt(template["prompt_version"]),
                         user=json.dumps({"loan": loan, "findings": compact,
                                          "sections": [s["key"] for s in template["sections"]]}, default=str),
                         schema=schema, loan_id=rv["loan_id"], prompt_version=template["prompt_version"],
                         context={"loan": loan, "findings": compact})
    allowed = json.dumps(loan, default=str)
    kept, removed = guard(res.data.get("sections", {}), findings, allowed)
    for r in removed:
        engine._log("memo_sentence_removed", review_id=review_id, **r)
    body = {"title": f"QC memo, {rv['loan_id']} (dummy, Harrow Creek Bank (fictional))",
            "sections": [{"key": s["key"], "title": s["title"], "sentences": kept.get(s["key"], [])}
                         for s in template["sections"] if s["key"] != "collateral"],
            "collateral_questionnaire": q, "suggested_rating": {"code": code, "name": name, "reasons": reasons}}
    prev = engine.store.q("SELECT memo_id, version FROM memo WHERE review_id = ? ORDER BY version DESC LIMIT 1",
                          review_id)
    return engine.store.add_row("memo", "MEMO", review_id=review_id, version=(prev[0]["version"] + 1) if prev else 1,
                                author="engine", suggested_rating_code=code, suggested_rating_name=name, body_json=body,
                                removed_json=removed, model=res.model, supersedes=prev[0]["memo_id"] if prev else None)


def edit(engine, review_id: str, author: str, sections: dict, reason: str) -> str:
    """L1's edited memo: a new version beside the draft, so the AI draft and the final stay comparable."""
    if not reason.strip():
        raise ValueError("an edit needs a written reason")
    prev = engine.store.q("SELECT * FROM memo WHERE review_id = ? ORDER BY version DESC LIMIT 1", review_id)
    if not prev:
        raise KeyError(f"no draft memo for {review_id}")
    p = prev[0]
    body = json.loads(p["body_json"])
    for s in body["sections"]:
        if s["key"] in sections:
            s["sentences"] = [{"text": t, "finding_ids": [], "edited_by": author} for t in sections[s["key"]]]
    body["edit_reason"] = reason
    return engine.store.add_row("memo", "MEMO", review_id=review_id, version=p["version"] + 1, author=author,
                                suggested_rating_code=p["suggested_rating_code"],
                                suggested_rating_name=p["suggested_rating_name"], body_json=body, removed_json=[],
                                model=None, supersedes=p["memo_id"])


def latest(engine, review_id: str) -> dict | None:
    rows = engine.store.q("SELECT * FROM memo WHERE review_id = ? ORDER BY version DESC LIMIT 1", review_id)
    if not rows:
        return None
    m = rows[0]
    m["body"] = json.loads(m.pop("body_json"))
    m["removed"] = json.loads(m.pop("removed_json") or "[]")
    return m
