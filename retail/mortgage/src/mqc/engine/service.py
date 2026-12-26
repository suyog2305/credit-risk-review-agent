"""The one entry point to the QC engine. The command line, the reviewer screen, a scheduler or an
enterprise front end all call these methods, so they all get the same behaviour.

  plan_sample / run_cycle      pick the sample, run every test in force, store results
  run_loans                    a targeted run on named loans (benches, outside-reviewer comparison)
  draft_memo / edit_memo       memo, rating rationale and collateral questionnaire from the findings
  decide                       L1, L2 and cure or rebuttal decisions (append-only)
  respond                      the team that made the loan rebuts or cures a defect
  order_reverification / ...   reverification orders and results
  add_action_plan / ...        corrective action plans
  summary / report             defect rates, human queue, trends, action plan progress
"""
from __future__ import annotations

import hashlib
from datetime import date, timedelta
from pathlib import Path

from mqc.engine import judgment as _j  # noqa: F401  (registers the built-in runners)
from mqc.engine.facts import loan_facts
from mqc.engine.judgment import JudgmentEnv
from mqc.engine.metrics import defect_summary, human_queue
from mqc.engine.packs import QCPack, load_pack
from mqc.engine.population import PopulationSource
from mqc.engine.registry import JUDGMENT_RUNNERS, POPULATIONS
from mqc.engine.rules_engine import run_rule
from mqc.engine.sampling import Selection, select
from mqc.engine.store import REVERIFICATION_KINDS, FindingsStore


class QCEngine:
    def __init__(self, pack: QCPack, population: PopulationSource, store: FindingsStore, audit=None,
                 judgment_env: JudgmentEnv | None = None, doc_index=None):
        self.pack, self.population, self.store, self.audit = pack, population, store, audit
        self.judgment_env = judgment_env
        self.doc_index = doc_index          # loan_id -> list of {doc_id, doc_type, ...}, read-only
        self._facts: dict[str, dict] | None = None

    @classmethod
    def from_settings(cls, settings, audit=None, judgment_env=None, store_path=None) -> "QCEngine":
        if settings.engine is None:
            raise RuntimeError("settings file has no 'engine' section")
        e = settings.engine
        pack = load_pack(settings.path(e.pack_dir))
        population = POPULATIONS.get(e.population.adapter)(settings, e.population)
        store = FindingsStore(store_path or settings.path(e.store_path))
        doc_index = None
        try:
            from mqc.sources.local_folder import make_source
            src = make_source(settings)
            doc_index = src.document_index
        except Exception:
            pass
        return cls(pack, population, store, audit, judgment_env, doc_index)

    # ---- helpers ----------------------------------------------------------------------------------
    def _log(self, event, **kw):
        if self.audit:
            self.audit.log(event, **kw)

    def facts(self, review_date: date) -> dict[str, dict]:
        if self._facts is None:
            self._facts = {lid: loan_facts(row, {"review_date": review_date})
                           for lid, row in self.population.rows().items()}
        return self._facts

    def _loan_facts(self, loan_id: str, review_date: date) -> dict:
        f = dict(self.facts(review_date)[loan_id])
        if self.doc_index is not None:
            try:
                f["_documents"] = sorted({d["doc_type"] for d in self.doc_index(loan_id)})
            except Exception:
                f["_documents"] = []
        return f

    def _new_cycle(self, plan, policy, population: int, target: int, suggested, review_date: date) -> str:
        return self.store.add_cycle(
            audit_type=plan.audit.name, audit_version=plan.audit.version, review_date=review_date.isoformat(),
            pack_name=self.pack.manifest.name, pack_version=self.pack.manifest.version,
            pack_fingerprint=self.pack.fingerprint, policy_version=policy.version,
            sampling_version=plan.sampling.version, population=population, target_size=target,
            suggested_size=suggested, run_id=getattr(self.audit, "run_id", None))

    async def _run_tests(self, cycle_id, review_id, loan_id, segment, audit_type, review_date, policy, scope,
                         run_judgment=True, tape_only=False):
        facts = self._loan_facts(loan_id, review_date)
        out = []
        for t in self.pack.tests_for(audit_type, segment, review_date):
            if t.check:
                if tape_only and not t.tape_only:
                    continue
                res = run_rule(t, facts, policy)
            elif run_judgment and not tape_only:
                res = await self._run_runner(loan_id, t, policy, facts)
            else:
                continue
            if scope == "population_scan" and res["outcome"] not in ("fail", "needs_review"):
                continue                                  # passes on unsampled loans aren't stored
            out.append(self._store(cycle_id, review_id, loan_id, scope, res))
        return out

    async def _run_runner(self, loan_id, test, policy, facts) -> dict:
        base = {"test_id": test.id, "test_version": test.version, "test_type": test.type,
                "severity": test.severity, "category": test.category, "subcategory": test.subcategory,
                "policy_version": policy.version}
        if self.judgment_env is None:
            return {**base, "outcome": "needs_review", "message": "document reader not connected in this run",
                    "values": {}}
        try:
            out = await JUDGMENT_RUNNERS.get(test.runner)(loan_id, test, policy, self.judgment_env, facts)
        except Exception as e:   # a broken runner never passes a loan
            out = {"outcome": "needs_review", "message": f"runner error: {type(e).__name__}: {e}", "values": {}}
        return {**base, **out}

    def _store(self, cycle_id, review_id, loan_id, scope, res):
        res = dict(res)
        cites = res.pop("citations", [])
        values = res.pop("values", {})
        rid = self.store.add_result(cycle_id=cycle_id, review_id=review_id, loan_id=loan_id, scope=scope,
                                    run_id=getattr(self.audit, "run_id", None), citations=cites, values=values,
                                    **res)
        self._log("test_result", cycle_id=cycle_id, loan_id=loan_id, scope=scope, result_id=rid,
                  test_id=res["test_id"], outcome=res["outcome"], severity=res["severity"])
        return rid

    # ---- cycles ----------------------------------------------------------------------------------
    def plan_sample(self, audit_type: str, review_date: date) -> Selection:
        plan = self.pack.audit(audit_type)
        return select(self.facts(review_date), plan.sampling, plan.audit.segments)

    async def run_cycle(self, audit_type: str, review_date: date, run_judgment: bool = True) -> str:
        plan = self.pack.audit(audit_type)
        policy = self.pack.policy_for(review_date)
        sel = self.plan_sample(audit_type, review_date)
        cycle_id = self._new_cycle(plan, policy, sel.population, sel.target_size, sel.suggested_statistical_size,
                                   review_date)
        self._log("cycle_started", cycle_id=cycle_id, audit_type=audit_type, review_date=str(review_date),
                  pack_fingerprint=self.pack.fingerprint, policy_version=policy.version, sample_size=len(sel.picks))
        for p in sel.picks:
            rid = self.store.add_review(cycle_id=cycle_id, loan_id=p.loan_id, segment=p.segment,
                                        sample_id=p.sample_id, sample_rule=p.rule, sample_reason=p.reason,
                                        review_scope=p.review_scope)
            await self._run_tests(cycle_id, rid, p.loan_id, p.segment, audit_type, review_date, policy, "sample",
                                  run_judgment)
        if plan.audit.population_scan:
            sampled = {p.loan_id for p in sel.picks}
            for lid, f in sorted(self.facts(review_date).items()):
                if f.get("segment") in plan.audit.segments and lid not in sampled:
                    await self._run_tests(cycle_id, None, lid, f["segment"], audit_type, review_date, policy,
                                          "population_scan", tape_only=True)
        self._log("cycle_finished", cycle_id=cycle_id)
        return cycle_id

    async def run_loans(self, audit_type: str, review_date: date, loan_ids: list[str], scope: str = "targeted",
                        cycle_id: str | None = None, run_judgment: bool = True) -> str:
        """Runs every test in force on named loans, outside the sample (no sample reason is given to them)."""
        plan = self.pack.audit(audit_type)
        policy = self.pack.policy_for(review_date)
        facts = self.facts(review_date)
        if cycle_id is None:
            cycle_id = self._new_cycle(plan, policy, len(loan_ids), len(loan_ids), None, review_date)
        for lid in loan_ids:
            seg = facts[lid]["segment"]
            if seg in plan.audit.segments:
                await self._run_tests(cycle_id, None, lid, seg, audit_type, review_date, policy, scope, run_judgment)
        return cycle_id

    # ---- memo ------------------------------------------------------------------------------------
    def draft_memo(self, review_id: str) -> str:
        from mqc.engine.memo import draft
        return draft(self, review_id)

    def edit_memo(self, review_id: str, author: str, sections: dict, reason: str) -> str:
        from mqc.engine.memo import edit
        return edit(self, review_id, author, sections, reason)

    # ---- decisions and responses -----------------------------------------------------------------
    def decide(self, review_id: str, kind: str, actor: str, reason: str, result_id: str | None = None,
               new_outcome: str | None = None, supersedes: str | None = None) -> str:
        did = self.store.add_decision(review_id, kind, actor, reason, result_id, new_outcome, supersedes)
        self._log("decision", decision_id=did, review_id=review_id, result_id=result_id, kind=kind, actor=actor,
                  new_outcome=new_outcome)
        return did

    def respond(self, result_id: str, kind: str, responder: str, team: str, text: str,
                document: bytes | None = None, document_name: str | None = None, uploads_dir: str | None = None) -> str:
        """The team that made the loan rebuts a defect or sends a document that cures it."""
        if kind not in ("rebuttal", "cure"):
            raise ValueError("a response is a rebuttal or a cure")
        if not text.strip():
            raise ValueError("a response needs written text")
        res = self.store.q("SELECT * FROM test_result WHERE result_id = ?", result_id)
        if not res or not res[0]["review_id"]:
            raise KeyError(f"{result_id} is not a sampled result")
        res = res[0]
        cyc = self.store.cycle(res["cycle_id"])
        due = _add_business_days(date.fromisoformat(cyc["review_date"]),
                                 self.pack.audit(cyc["audit_type"]).audit.timelines.response_due_business_days)
        path = sha = None
        if document is not None:
            if not uploads_dir:
                raise ValueError("uploads_dir is needed to keep the document")
            sha = hashlib.sha256(document).hexdigest()
            safe = "".join(c for c in (document_name or "upload.pdf") if c.isalnum() or c in "._-")[:80] or "upload.pdf"
            target = Path(uploads_dir) / res["loan_id"] / f"{sha[:12]}_{safe}"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(document)
            path = str(target)
        rid = self.store.add_row("response", "RSP", review_id=res["review_id"], result_id=result_id, kind=kind,
                                 responder=responder, team=team, text=text, document_path=path,
                                 document_sha256=sha, due_date=due.isoformat())
        self.store.add_decision(res["review_id"], f"response_{kind}", responder, text, result_id)
        self._log("response", response_id=rid, result_id=result_id, kind=kind, team=team, document_sha256=sha)
        return rid

    # ---- reverification --------------------------------------------------------------------------
    def order_reverification(self, review_id: str, kind: str, vendor: str = "mock_verifier") -> str:
        if kind not in REVERIFICATION_KINDS:
            raise ValueError(f"unknown reverification kind '{kind}'; use one of {sorted(REVERIFICATION_KINDS)}")
        order_id = f"RVO-{hashlib.sha256(f'{review_id}{kind}'.encode()).hexdigest()[:10]}"
        self.store.add_row("reverification", "RVE", key="event_id", order_id=order_id, review_id=review_id,
                           kind=kind, status="ordered", vendor=vendor)
        self._log("reverification_ordered", order_id=order_id, review_id=review_id, kind=kind)
        return order_id

    def receive_reverification(self, order_id: str, result: dict, discrepancy: bool) -> None:
        first = self.store.q("SELECT * FROM reverification WHERE order_id = ? ORDER BY created_at LIMIT 1", order_id)
        if not first:
            raise KeyError(order_id)
        o = first[0]
        self.store.add_row("reverification", "RVE", key="event_id", order_id=order_id, review_id=o["review_id"],
                           kind=o["kind"], status="received", vendor=o["vendor"], result_json=result,
                           discrepancy=int(discrepancy))
        self._log("reverification_received", order_id=order_id, discrepancy=discrepancy)

    def reverifications(self, cycle_id: str) -> list[dict]:
        rows = self.store.q("""SELECT r.* FROM reverification r JOIN review v USING (review_id)
                               WHERE v.cycle_id = ? ORDER BY r.created_at, r.rowid""", cycle_id)
        latest: dict = {}
        for r in rows:
            latest[r["order_id"]] = r
        return list(latest.values())

    # ---- corrective action plans -----------------------------------------------------------------
    def add_action_plan(self, root_cause: str, target_reduction_pct: float, owner: str, due_date: str,
                        category: str | None = None, test_id: str | None = None, training: str | None = None,
                        baseline_rate_pct: float | None = None) -> str:
        if not (category or test_id):
            raise ValueError("an action plan targets a defect category or a test")
        plan_id = f"CAP-{hashlib.sha256(f'{category}{test_id}{root_cause}{due_date}'.encode()).hexdigest()[:8]}"
        self.store.add_row("action_plan", "CAE", key="event_id", plan_id=plan_id, category=category, test_id=test_id,
                           root_cause=root_cause, target_reduction_pct=target_reduction_pct,
                           baseline_rate_pct=baseline_rate_pct, owner=owner, due_date=due_date, training=training,
                           status="open")
        return plan_id

    def update_action_plan(self, plan_id: str, status: str, note: str) -> None:
        cur = self.store.q("SELECT * FROM action_plan WHERE plan_id = ? ORDER BY created_at DESC, rowid DESC LIMIT 1",
                           plan_id)
        if not cur:
            raise KeyError(plan_id)
        c = {k: v for k, v in cur[0].items() if k not in ("event_id", "created_at", "status", "note")}
        self.store.add_row("action_plan", "CAE", key="event_id", **c, status=status, note=note)

    # ---- outside reviewer comparison -------------------------------------------------------------
    async def compare_outside_review(self, audit_type: str, review_date: date, reviewer: str,
                                     findings: list[dict]) -> dict:
        from mqc.engine.outside import compare
        return await compare(self, audit_type, review_date, reviewer, findings)

    # ---- reporting -------------------------------------------------------------------------------
    def summary(self, cycle_id: str) -> dict:
        cyc = self.store.cycle(cycle_id)
        plan = self.pack.audit(cyc["audit_type"])
        scan = self.store.results(cycle_id, scope="population_scan")
        return {"cycle": cyc,
                "defects": defect_summary(self.store, cycle_id, self.pack.taxonomy, plan.audit.defect_rate.target_net_pct),
                "human_queue": human_queue(self.store, cycle_id, self.pack.taxonomy),
                "population_scan_fails": [{"loan_id": r["loan_id"], "test_id": r["test_id"], "message": r["message"]}
                                          for r in scan if r["outcome"] == "fail"]}

    def report(self, cycle_id: str | None = None) -> dict:
        from mqc.engine.reports import build_report
        return build_report(self, cycle_id)


def _add_business_days(d: date, n: int) -> date:
    while n > 0:
        d += timedelta(days=1)
        if d.weekday() < 5:
            n -= 1
    return d
