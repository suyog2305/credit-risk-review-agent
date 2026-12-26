"""QC engine core: pack loading, plug-in contracts, sampling, store, and config-only change."""
import asyncio
import re
import shutil
import sqlite3
from datetime import date
from pathlib import Path

import pytest
import yaml

from mqc.config import REPO_ROOT, load_settings
from mqc.engine import checks as _checks  # noqa: F401
from mqc.engine.checks import CheckOutcome
from mqc.engine.facts import loan_facts
from mqc.engine.packs import PackError, load_pack
from mqc.engine.population import InMemory
from mqc.engine.registry import CHECKS
from mqc.engine.sampling import render, statistical_size
from mqc.engine.service import QCEngine
from mqc.engine.store import FindingsStore

PACK = REPO_ROOT / "qc_config"
DAY = date(2026, 11, 30)


@pytest.fixture(scope="module")
def engine():
    return QCEngine.from_settings(load_settings(), store_path=":memory:")


def _copy_pack(tmp_path) -> Path:
    dst = tmp_path / "pack"
    shutil.copytree(PACK, dst)
    return dst


def _edit(path: Path, fn):
    data = yaml.safe_load(path.read_text())
    fn(data)
    path.write_text(yaml.safe_dump(data, sort_keys=False))


# ---- pack ---------------------------------------------------------------------------------------

def test_pack_loads_and_fingerprint_is_stable():
    a, b = load_pack(PACK), load_pack(PACK)
    assert a.fingerprint == b.fingerprint and len(a.fingerprint) == 16
    ids = [t.id for t in a.tests_for("post_closing", "Residential Mortgage", DAY)]
    assert ids == [f"R{i}" for i in range(1, 42)]                      # one version of each test in force
    assert len(a.tests_for("post_closing", "Home Equity", DAY)) == 30
    assert len(a.tests_for("post_closing", "Res. Mortgage GNMA Buyout", DAY)) == 28


def test_pack_fingerprint_changes_when_a_threshold_changes(tmp_path):
    p = _copy_pack(tmp_path)
    before = load_pack(p).fingerprint
    _edit(p / "policy.yaml", lambda d: d["versions"][0]["values"].update(fico_drop_trigger_points=90))
    assert load_pack(p).fingerprint != before


@pytest.mark.parametrize("field,value,msg", [
    ("severity", "catastrophic", "not in the taxonomy"),
    ("check", "no_such_check", "not registered"),
    ("subcategory", "weather", "not under"),
])
def test_pack_refuses_bad_references(tmp_path, field, value, msg):
    p = _copy_pack(tmp_path)
    _edit(p / "catalogue/residential.yaml", lambda d: d["tests"][0].update({field: value}))
    with pytest.raises(PackError, match=msg):
        load_pack(p)


def test_pack_refuses_unknown_fields(tmp_path):
    p = _copy_pack(tmp_path)
    _edit(p / "catalogue/residential.yaml", lambda d: d["tests"][0].update(severety="eligibility"))
    with pytest.raises(PackError, match="severety"):
        load_pack(p)


def test_new_test_version_takes_over_on_its_effective_date(tmp_path):
    p = _copy_pack(tmp_path)

    def add_v2(d):
        v1 = next(t for t in d["tests"] if t["id"] == "R39")
        v1["effective_to"] = date(2027, 2, 28)
        v2 = dict(v1, version=2, effective_from=date(2027, 3, 1), effective_to=None, severity="moderate")
        d["tests"].append(v2)
    _edit(p / "catalogue/residential.yaml", add_v2)
    pack = load_pack(p)
    old = next(t for t in pack.tests_for("post_closing", "Residential Mortgage", DAY) if t.id == "R39")
    new = next(t for t in pack.tests_for("post_closing", "Residential Mortgage", date(2027, 3, 1)) if t.id == "R39")
    assert (old.version, new.version, new.severity) == (1, 2, "moderate")


def test_overlapping_versions_are_refused(tmp_path):
    p = _copy_pack(tmp_path)
    _edit(p / "catalogue/residential.yaml",
          lambda d: d["tests"].append(dict(next(t for t in d["tests"] if t["id"] == "R39"), version=2)))
    with pytest.raises(PackError, match="overlap"):
        load_pack(p)


# ---- check contract -----------------------------------------------------------------------------

@pytest.mark.parametrize("name", CHECKS.names())
def test_every_check_meets_the_contract(name):
    policy = load_pack(PACK).policy_for(DAY).values
    fn = CHECKS.get(name)
    if name.startswith("test_only_"):
        pytest.skip("registered by another test")
    empty = fn({}, policy, {})
    assert isinstance(empty, CheckOutcome) and empty.outcome in ("needs_review", "not_applicable")  # never pass or fail
    full = {"dpd": 120, "risk_rating_code": 1, "accrual_status": "Accrual", "fico_original": 780,
            "fico_refresh": 600, "fico_refresh_date": "2026-09-30", "risk_rating_date": "2026-09-30",
            "flood_zone": "AE", "flood_cert_flag": "N", "flood_insurance_flag": "N", "payment_history_12m": "000000001234",
            "buyout_date": "2026-11-15", "_documents": ["note"]}
    params = {"conditions": {"require": [{"left": "tape.dpd", "op": "<", "right": 90}]},
              "required_documents_present": {"documents": ["note", "appraisal"]}}.get(name, {})
    a, b = fn(dict(full), policy, params), fn(dict(full), policy, params)
    assert a == b and a.outcome in {"pass", "fail", "not_applicable", "needs_review"} and a.values


# ---- sampling -----------------------------------------------------------------------------------

def test_reason_templates():
    t = "Low FICO ({fico})[; util {util}% | bal ${bal_k}K||; bal ${bal_k}K]"
    assert render(t, {"fico": 612, "util": 45, "bal_k": 80}) == "Low FICO (612); util 45% | bal $80K"
    assert render(t, {"fico": 612, "util": None, "bal_k": 80}) == "Low FICO (612); bal $80K"
    assert render("Seriously delinquent ({dpd} DPD); [FICO {fico}; ]bal ${bal_k}K",
                  {"dpd": 95, "fico": None, "bal_k": 210}) == "Seriously delinquent (95 DPD); bal $210K"


def test_statistical_size_matches_hand_calculation():
    # n0 = 1.96^2 x 0.1 x 0.9 / 0.1^2 = 34.57; n = 34.57 / (1 + 33.57/121) = 27.06 -> 28
    assert statistical_size(121, 0.95, 0.10, 0.10) == 28


def test_sample_is_repeatable_and_reasons_follow_the_formats(engine):
    a = engine.plan_sample("post_closing", DAY)
    b = engine.plan_sample("post_closing", DAY)
    assert [(p.loan_id, p.reason) for p in a.picks] == [(p.loan_id, p.reason) for p in b.picks]
    assert len(a.picks) == 40
    cfg = engine.pack.audit("post_closing").sampling
    templates = [r.template for r in cfg.rules] + [cfg.baseline.template]
    patterns = [_template_regex(t) for t in templates]
    for p in a.picks:
        assert any(re.fullmatch(rx, p.reason) for rx in patterns), p.reason


def _template_regex(t: str) -> str:
    out, i = "", 0
    for m in re.finditer(r"\[([^\[\]]*)\]", t):
        out += _lit(t[i:m.start()]) + "(?:" + "|".join(_lit(a) for a in m.group(1).split("||")) + ")?"
        i = m.end()
    return out + _lit(t[i:])


def _lit(s: str) -> str:
    return re.sub(r"\\\{[a-z_]+\\\}", r"[^;|]+?", re.escape(s))


def test_top_pct_rule_and_baseline_fill():
    from mqc.engine.models import SamplingConfig
    from mqc.engine.sampling import select
    rows = {f"L{i:02d}": {"loan_id": f"L{i:02d}", "segment": "S", "current_upb": i * 1000.0, "dpd": 0}
            for i in range(1, 21)}
    facts = {k: loan_facts(v) for k, v in rows.items()}
    cfg = SamplingConfig(version="t", target_size=6, seed=1, review_scope={"S": "scope"},
                         rules=[{"name": "big", "when": [{"field": "current_upb", "op": "top_pct", "value": 10}],
                                 "sort_by": "current_upb", "template": "Big (${bal_k} K)"}],
                         baseline={"stratify_by": "segment", "template": "Base; bal ${bal_k}K"})
    sel = select(facts, cfg, ["S"])
    big = sorted(p.loan_id for p in sel.picks if p.rule == "big")
    assert big == ["L19", "L20"] and len(sel.picks) == 6
    assert sel.picks == select(facts, cfg, ["S"]).picks


# ---- store --------------------------------------------------------------------------------------

def _tiny_cycle():
    store = FindingsStore(":memory:")
    cid = store.add_cycle(audit_type="t", audit_version="1", review_date="2026-11-30", pack_name="p",
                          pack_version="1", pack_fingerprint="f", policy_version="1", sampling_version="1",
                          population=2, target_size=2)
    r1 = store.add_review(cycle_id=cid, loan_id="A", segment="S", sample_id="S-001", sample_rule="x",
                          sample_reason="x", review_scope="x")
    r2 = store.add_review(cycle_id=cid, loan_id="B", segment="S", sample_id="S-002", sample_rule="x",
                          sample_reason="x", review_scope="x")
    common = dict(cycle_id=cid, scope="sample", test_version=1, test_type="rule", severity="eligibility",
                  category="credit", subcategory="income")
    f1 = store.add_result(review_id=r1, loan_id="A", test_id="T1", outcome="fail", **common)
    f2 = store.add_result(review_id=r2, loan_id="B", test_id="T1", outcome="fail", **common)
    return store, cid, (r1, r2), (f1, f2)


def test_store_is_append_only():
    store, cid, (r1, _), (f1, _) = _tiny_cycle()
    store.add_decision(r1, "l1_agree", "L1 reviewer", "agree with the engine", f1)
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        store.db.execute("UPDATE test_result SET outcome = 'pass' WHERE result_id = ?", (f1,))
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        store.db.execute("DELETE FROM decision")


def test_override_and_cure_are_new_records_and_move_the_net_rate():
    store, cid, (r1, r2), (f1, f2) = _tiny_cycle()
    from mqc.engine.metrics import defect_summary
    tax = load_pack(PACK).taxonomy
    assert defect_summary(store, cid, tax)["net_defect_rate_pct"] == 100.0
    store.add_decision(r1, "response_cure", "origination team", "uploaded corrected flood certificate", f1)
    store.add_decision(r1, "cure_accepted", "L1 reviewer", "certificate checked against the property", f1)
    store.add_decision(r2, "l1_override", "L1 reviewer", "policy exception approved on file", f2, new_outcome="pass")
    s = defect_summary(store, cid, tax, target_net_pct=5)
    assert (s["gross_defect_rate_pct"], s["net_defect_rate_pct"], s["net_rate_within_target"]) == (100.0, 0.0, True)
    assert store.q("SELECT outcome FROM test_result WHERE result_id = ?", f1)[0]["outcome"] == "fail"  # history kept


def test_decisions_need_a_reason_and_a_valid_kind():
    store, cid, (r1, _), (f1, _) = _tiny_cycle()
    with pytest.raises(ValueError, match="reason"):
        store.add_decision(r1, "l1_override", "L1", " ", f1, new_outcome="pass")
    with pytest.raises(ValueError, match="unknown decision kind"):
        store.add_decision(r1, "approve_everything", "L1", "why", f1)
    with pytest.raises(ValueError, match="cannot change an outcome"):
        store.add_decision(r1, "l1_agree", "L1", "fine", f1, new_outcome="pass")


# ---- cycle and config-only change ---------------------------------------------------------------

def test_cycle_catches_the_planted_tape_flags(engine):
    cid = asyncio.run(engine.run_cycle("post_closing", DAY, run_judgment=False))
    fails = {(r["test_id"], r["loan_id"], r["scope"]) for r in engine.store.results(cid) if r["outcome"] == "fail"}
    caught = {(t, lid) for t, lid, _ in fails}
    assert {("R36", "LN-000064"), ("R38", "LN-000017"), ("R39", "LN-000004"), ("R27", "LN-000061")} <= caught
    cyc = engine.store.cycle(cid)
    assert cyc["pack_fingerprint"] == engine.pack.fingerprint and cyc["policy_version"] == "2020.1"


def test_a_new_test_is_added_with_config_only(tmp_path):
    """A stricter nonaccrual rule (60 days) as a new catalogue entry and policy key: no code change."""
    p = _copy_pack(tmp_path)

    def add_test(d):
        base = next(t for t in d["tests"] if t["id"] == "R39")
        d["tests"].append(dict(base, id="R99", question="Stricter nonaccrual trigger (dummy)",
                               params={}, severity="informational"))
    _edit(p / "catalogue/residential.yaml", add_test)
    rows = {"X1": {"loan_id": "X1", "segment": "Residential Mortgage", "dpd": 95, "accrual_status": "Accrual",
                   "current_upb": 1000, "risk_rating_code": 3, "flood_zone": "X"}}
    eng = QCEngine(load_pack(p), InMemory(rows), FindingsStore(":memory:"))
    cid = asyncio.run(eng.run_cycle("post_closing", DAY, run_judgment=False))
    got = {r["test_id"]: r["outcome"] for r in eng.store.results(cid)}
    assert got["R99"] == "fail" and got["R39"] == "fail"


def test_a_new_check_is_a_registered_plug_in(tmp_path):
    @CHECKS.register("test_only_balance_cap")
    def _cap(facts, policy, params):
        return CheckOutcome("fail" if facts["current_upb"] > params["cap"] else "pass", "cap",
                            {"current_upb": facts["current_upb"]})
    p = _copy_pack(tmp_path)
    _edit(p / "catalogue/residential.yaml", lambda d: d["tests"].append(dict(
        d["tests"][0], id="R98", check="test_only_balance_cap", params={"cap": 500}, tape_only=True)))
    rows = {"X1": {"loan_id": "X1", "segment": "Residential Mortgage", "dpd": 0, "accrual_status": "Accrual",
                   "current_upb": 1000, "risk_rating_code": 1, "flood_zone": "X"}}
    eng = QCEngine(load_pack(p), InMemory(rows), FindingsStore(":memory:"))
    cid = asyncio.run(eng.run_cycle("post_closing", DAY, run_judgment=False))
    assert {r["test_id"]: r["outcome"] for r in eng.store.results(cid)}["R98"] == "fail"


def test_a_broken_check_never_passes_a_loan(tmp_path):
    @CHECKS.register("test_only_broken")
    def _broken(facts, policy, params):
        raise ZeroDivisionError("boom")
    p = _copy_pack(tmp_path)
    _edit(p / "catalogue/residential.yaml", lambda d: d["tests"].append(dict(
        d["tests"][0], id="R97", check="test_only_broken")))
    rows = {"X1": {"loan_id": "X1", "segment": "Residential Mortgage", "dpd": 0, "accrual_status": "Accrual",
                   "current_upb": 1000, "risk_rating_code": 1, "flood_zone": "X"}}
    eng = QCEngine(load_pack(p), InMemory(rows), FindingsStore(":memory:"))
    cid = asyncio.run(eng.run_cycle("post_closing", DAY, run_judgment=False))
    r97 = next(r for r in eng.store.results(cid) if r["test_id"] == "R97")
    assert r97["outcome"] == "needs_review" and "check error" in r97["message"]


def _strategy_cfg(**strategy):
    from mqc.engine.models import SamplingConfig
    return SamplingConfig(version="t", target_size=8, seed=7, review_scope={"S": "scope"}, strategy=strategy,
                          rules=[{"name": "late", "when": [{"field": "dpd", "op": ">=", "value": 30}],
                                  "sort_by": "dpd", "template": "Late ({dpd} DPD)"},
                                 {"name": "big", "when": [{"field": "current_upb", "op": ">=", "value": 900}],
                                  "sort_by": "current_upb", "template": "Big (${bal_k} K)"}],
                          baseline={"stratify_by": "segment", "template": "Base; bal ${bal_k}K"})


def _strategy_facts():
    rows = {}
    for i in range(1, 31):
        rows[f"L{i:02d}"] = {"loan_id": f"L{i:02d}", "segment": "S", "dpd": 30 + i if i <= 10 else 0,
                             "current_upb": 1000.0 if 11 <= i <= 14 else 100.0}
    return {k: loan_facts(v) for k, v in rows.items()}


def test_floor_then_risk_gives_every_reason_its_floor_then_fills_by_priority():
    from mqc.engine.sampling import select
    sel = select(_strategy_facts(), _strategy_cfg(name="floor_then_risk", floor_per_reason=2, baseline_floor=1), ["S"])
    by_rule = {}
    for p in sel.picks:
        by_rule.setdefault(p.rule, []).append(p.loan_id)
    assert len(by_rule["big"]) == 2 and len(by_rule["baseline"]) == 1
    assert len(by_rule["late"]) == 5                     # its floor of 2, then the 3 risk-fill slots left
    assert sorted(by_rule["late"]) == ["L06", "L07", "L08", "L09", "L10"]   # most days past due first


def test_switching_strategy_is_config_only():
    from mqc.engine.sampling import select
    sel = select(_strategy_facts(), _strategy_cfg(name="first_match"), ["S"])
    assert {p.rule for p in sel.picks} == {"late"}       # priority order fills all 8 slots with late loans


def test_floors_larger_than_the_sample_are_refused():
    from mqc.engine.sampling import select
    with pytest.raises(ValueError, match="floors add up"):
        select(_strategy_facts(), _strategy_cfg(name="floor_then_risk", floor_per_reason=5), ["S"])
