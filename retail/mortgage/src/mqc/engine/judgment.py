"""Judgment runners: read documents through the read-only tools, cite pages, and let plain code decide.

A runner is registered by name and used by catalogue entries with type: judgment. A new
judgment test reuses a runner with its own instruction; a new runner is one registered function.
"""
from __future__ import annotations

from dataclasses import dataclass

from mqc.engine.models import PolicyVersion, TestEntry
from mqc.engine.registry import JUDGMENT_RUNNERS


@dataclass
class JudgmentEnv:
    settings: object
    tools: object
    router: object
    audit: object
    prompts_dir: object = None      # the QC pack's prompts folder: versioned instructions live there

    def prompt(self, version: str) -> str:
        from pathlib import Path
        p = Path(self.prompts_dir) / f"{version}.md"
        if not p.exists():
            raise FileNotFoundError(f"prompt '{version}' not found in {self.prompts_dir}")
        return p.read_text()


@JUDGMENT_RUNNERS.register("income_check")
async def income_check(loan_id: str, test: TestEntry, policy: PolicyVersion, env: JudgmentEnv,
                       facts: dict | None = None) -> dict:
    from mqc.agents.income_check.agent import HERE, IncomeCheckAgent
    agent = IncomeCheckAgent(env.settings, env.tools, env.router, env.audit)
    if test.prompt_version and test.prompt_version != agent.prompt_version:
        agent.prompt_version = test.prompt_version
        agent.system = (HERE / f"prompt_{test.prompt_version}.md").read_text()
    if "income_variance_tolerance_pct" in policy.values:
        agent.tolerance = policy.values["income_variance_tolerance_pct"]
    f = await agent.run(loan_id)
    outcome = {"pass": "pass", "fail": "fail"}.get(f["result"], "needs_review")
    message = "; ".join(f.get("reasons", [])) or (
        f"variance {f.get('variance_pct')}% against {agent.tolerance}% tolerance" if "variance_pct" in f else f["result"])
    values = {k: f[k] for k in ("stated_monthly", "supported_monthly", "variance_pct") if k in f}
    return {"outcome": outcome, "message": message, "values": values, "citations": f.get("citations", []),
            "prompt_version": agent.prompt_version, "model": f.get("model")}


@JUDGMENT_RUNNERS.register("extract_and_check")
async def extract_and_check(loan_id: str, test: TestEntry, policy: PolicyVersion, env: JudgmentEnv,
                            facts: dict | None = None) -> dict:
    """The model reads the listed fields from the documents, with a quote for each; the citation guardrail
    drops anything not on its page; plain code computes and checks the catalogue's conditions."""
    from mqc.engine.compute import COMPUTE
    from mqc.engine.conditions import evaluate
    from mqc.guardrails import citations as guard

    params = test.params
    fields = params.get("fields", [])
    def types(f):
        return f["doc_type"] if isinstance(f["doc_type"], list) else [f["doc_type"]]
    need_types = sorted({t for f in fields for t in types(f)})
    docs = await env.tools.list_documents(loan_id)
    have = {d_["doc_type"] for d_ in docs}
    if "required_documents" in params:
        missing = [t for t in params["required_documents"] if t not in have]
    else:   # each field needs one of its document types (a field can name alternatives, e.g. note or agreement)
        missing = sorted({" or ".join(types(f)) for f in fields if not set(types(f)) & have})
    base = {"prompt_version": test.prompt_version}
    # conditions that need no document are checked first: a test that doesn't apply needs no file
    def uses_docs(c):
        return any(str(c.get(k, "")).startswith("doc.") for k in ("left", "right"))
    pre = [c for c in params.get("applies_when", []) if not uses_docs(c)]
    if pre:
        out, msg, vals = evaluate(pre, [], {"tape": facts or {}, "policy": policy.values, "doc": {}, "docs": sorted(have)})
        if out == "not_applicable":
            return {**base, "outcome": out, "message": msg, "values": vals, "citations": []}
    if missing:
        return {**base, "outcome": "needs_review", "message": "missing documents: " + ", ".join(missing),
                "values": {"missing_documents": missing}, "citations": []}

    pages, page_text = [], {}
    for d_ in docs:
        if d_["doc_type"] in need_types:
            for p in await env.tools.get_pages(loan_id, d_["doc_id"]):
                pages.append({**p, "doc_type": d_["doc_type"]})
                page_text[(p["doc_id"], p["page"])] = p["text"]
    extracted, cites = {}, []
    if fields and pages:
        schema = {"type": "object", "properties": {"fields": {"type": "array", "items": {
            "type": "object", "properties": {"name": {"type": "string", "enum": [f["name"] for f in fields]},
                                             "value": {"type": "string"}, "doc_id": {"type": "string"},
                                             "page": {"type": "integer"}, "quote": {"type": "string"}},
            "required": ["name", "value", "doc_id", "page", "quote"], "additionalProperties": False}}},
            "required": ["fields"], "additionalProperties": False}
        system = env.prompt(test.prompt_version or "extract_fields_v1")
        ask = "Fields to find:\n" + "\n".join(f"- {f['name']}: the value labelled '{f['label']}' on the "
                                              f"{' or '.join(types(f))}" for f in fields)
        user = ask + "\n\n" + "\n\n".join(f"=== doc_id: {p['doc_id']} | type: {p['doc_type']} | page: {p['page']} ===\n"
                                          f"{p['text']}" for p in pages)
        res = env.router.ask("extract_fields", system=system, user=user, schema=schema, loan_id=loan_id,
                             prompt_version=test.prompt_version or "extract_fields_v1",
                             context={"pages": pages, "fields": fields})
        for f in res.data.get("fields", []):
            ok, why = guard.check(f, page_text)
            if ok and f["name"] not in extracted:
                extracted[f["name"]] = f["value"]
                cites.append({"doc_id": f["doc_id"], "page": f["page"], "quote": f["quote"], "field": f["name"]})
            elif not ok:
                env.audit.log("citation_rejected", loan_id=loan_id, test_id=test.id, field=f.get("name"), reason=why)
        base["model"] = res.model
    envr = {"tape": facts or {}, "policy": policy.values, "doc": extracted, "docs": sorted(have)}
    for c in params.get("compute", []):
        from mqc.engine.conditions import resolve
        extracted[c["name"]] = COMPUTE.get(c["fn"])(*[resolve(a, envr) for a in c.get("args", [])])
    outcome, message, values = evaluate(params.get("applies_when", []), params.get("require", []), envr)
    if outcome in ("pass", "fail") and not cites and fields:
        outcome, message = "needs_review", "no cited evidence for the documents this test reads"
    return {**base, "outcome": outcome, "message": message, "values": values, "citations": cites}
