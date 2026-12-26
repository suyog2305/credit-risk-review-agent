"""Income-check agent: is the income on the application supported by the paystub and W-2s?

The model reads and quotes. Plain code does the maths. The guardrail drops anything
without real evidence. Every step is in the audit log.
"""
from __future__ import annotations

from pathlib import Path

import yaml

from mqc.guardrails import citations as guard
from mqc.rules import income as rules

HERE = Path(__file__).parent
FIELDS = ["stated_monthly_income", "pay_frequency", "current_base_pay", "paystub_pay_date", "w2_wages"]
SCHEMA = {
    "type": "object",
    "properties": {"fields": {"type": "array", "items": {
        "type": "object",
        "properties": {"name": {"type": "string", "enum": FIELDS}, "value": {"type": "string"},
                       "doc_id": {"type": "string"}, "page": {"type": "integer"}, "quote": {"type": "string"}},
        "required": ["name", "value", "doc_id", "page", "quote"], "additionalProperties": False}}},
    "required": ["fields"], "additionalProperties": False,
}


class IncomeCheckAgent:
    name = "income_check"

    def __init__(self, settings, tools, router, audit):
        self.settings, self.tools, self.router, self.audit = settings, tools, router, audit
        cfg = settings.agents[self.name]
        self.prompt_version = cfg.prompt_version
        self.system = (HERE / f"prompt_{cfg.prompt_version}.md").read_text()
        self.playbook = yaml.safe_load((HERE / "playbook.yaml").read_text())
        self.tolerance = settings.rules.income_variance_tolerance_pct

    def _finding(self, loan_id, result, **extra):
        return {"loan_id": loan_id, "test": self.playbook["test"], "result": result,
                "prompt_version": self.prompt_version, **extra}

    async def run(self, loan_id: str) -> dict:
        self.audit.log("agent_started", agent=self.name, loan_id=loan_id, prompt_version=self.prompt_version)

        # 1. documents present?
        docs = await self.tools.list_documents(loan_id)
        counts = {}
        for d in docs:
            counts[d["doc_type"]] = counts.get(d["doc_type"], 0) + 1
        missing = [f"{t} (need {n}, found {counts.get(t, 0)})"
                   for t, n in self.playbook["required_documents"].items() if counts.get(t, 0) < n]
        if missing:
            return self._log(self._finding(loan_id, "needs_review", reasons=["missing documents: " + ", ".join(missing)],
                                           citations=[]))

        # 2. read the pages
        pages, page_text = [], {}
        for d in docs:
            if d["doc_type"] in self.playbook["required_documents"]:
                for p in await self.tools.get_pages(loan_id, d["doc_id"]):
                    pages.append({**p, "doc_type": d["doc_type"]})
                    page_text[(p["doc_id"], p["page"])] = p["text"]

        # 3. the model extracts values with quotes
        user = "\n\n".join(f"=== doc_id: {p['doc_id']} | type: {p['doc_type']} | page: {p['page']} ===\n{p['text']}"
                           for p in pages)
        res = self.router.ask("extract_income", system=self.system, user=user, schema=SCHEMA,
                              loan_id=loan_id, prompt_version=self.prompt_version, context={"pages": pages})

        # 4. guardrail on each value
        kept = []
        for f in res.data.get("fields", []):
            ok, why = guard.check(f, page_text)
            if ok:
                kept.append(f)
            else:
                self.audit.log("citation_rejected", loan_id=loan_id, field=f.get("name"),
                               doc_id=f.get("doc_id"), page=f.get("page"), reason=why)

        def first(name):
            return next((f for f in kept if f["name"] == name), None)

        stated, freq, base = first("stated_monthly_income"), first("pay_frequency"), first("current_base_pay")
        w2 = [f for f in kept if f["name"] == "w2_wages"]

        # 5. plain-code rules
        calc = rules.evaluate(stated and stated["value"], freq and freq["value"], base and base["value"],
                              [f["value"] for f in w2], self.tolerance)
        used = [f for f in [stated, freq, base, *w2] if f]
        cites = [{"doc_id": f["doc_id"], "page": f["page"], "quote": f["quote"], "field": f["name"]} for f in used]
        finding = self._finding(loan_id, calc.pop("result"), citations=cites, model=res.model,
                                model_profile=res.profile, **calc)

        # 6. guardrail on the whole finding
        failed = guard.check_all(cites, page_text)
        if finding["result"] in ("pass", "fail") and (failed or not cites):
            self.audit.log("finding_rejected", loan_id=loan_id,
                           reasons=[why for _, why in failed] or ["no citations"])
            return self._finding(loan_id, "rejected", reasons=["finding failed the citation guardrail"],
                                 citations=[])
        return self._log(finding)

    def _log(self, finding):
        self.audit.log("finding", **finding)
        return finding
