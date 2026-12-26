"""Sample selection in plain code: the same tape and config always give the same sample.

Reasons are rendered from the templates in the sampling config, so the wording is config,
not code. Rules are checked in order; the first match is the loan's reason. Loans no rule
picked fill the rest of the sample, stratified by segment with a fixed seed.
"""
from __future__ import annotations

import math
import random
import re
import string
from dataclasses import dataclass, field

from mqc.engine.models import SamplingConfig
from mqc.engine.registry import PREDICATES, SAMPLE_STRATEGIES

# ---- predicates --------------------------------------------------------------------------------

@PREDICATES.register(">=")
def _ge(v, t, ctx): return v is not None and v >= t
@PREDICATES.register(">")
def _gt(v, t, ctx): return v is not None and v > t
@PREDICATES.register("<=")
def _le(v, t, ctx): return v is not None and v <= t
@PREDICATES.register("<")
def _lt(v, t, ctx): return v is not None and v < t
@PREDICATES.register("==")
def _eq(v, t, ctx): return v == t
@PREDICATES.register("in")
def _in(v, t, ctx): return v in t
@PREDICATES.register("not_null")
def _nn(v, t, ctx): return v not in (None, "")


@PREDICATES.register("top_pct")
def _top_pct(v, t, ctx):
    """True when the value is in the top t% of the rule's population for that field."""
    if v is None:
        return False
    return v >= ctx["top_cut"](ctx["field"], t)


# ---- reason templates --------------------------------------------------------------------------

_GROUP = re.compile(r"\[([^\[\]]*)\]")


class _Missing(Exception):
    pass


def _fill(text: str, facts: dict) -> str:
    out = []
    for literal, name, spec, conv in string.Formatter().parse(text):
        out.append(literal)
        if name is None:
            continue
        v = facts.get(name)
        if v in (None, ""):
            raise _Missing(name)
        out.append(format(v, spec or ""))
    return "".join(out)


def render(template: str, facts: dict) -> str:
    """{field} fills a value; [..] drops when a value inside is missing; [A||B] takes the first that fills."""
    def group(mt):
        for alt in mt.group(1).split("||"):
            try:
                return _fill(alt, facts)
            except _Missing:
                continue
        return ""
    return _fill(_GROUP.sub(group, template), facts)


# ---- size calculator ---------------------------------------------------------------------------

_Z = {0.90: 1.645, 0.95: 1.96, 0.99: 2.576}


def statistical_size(population: int, confidence: float, margin: float, expected_rate: float) -> int:
    """Sample size for estimating a defect rate, with the finite-population correction."""
    z = _Z.get(round(confidence, 2))
    if z is None:
        raise ValueError(f"confidence {confidence} not supported; use one of {sorted(_Z)}")
    n0 = z * z * expected_rate * (1 - expected_rate) / (margin * margin)
    return min(population, math.ceil(n0 / (1 + (n0 - 1) / population)))


# ---- selection ---------------------------------------------------------------------------------

@dataclass
class Pick:
    sample_id: str
    loan_id: str
    segment: str
    rule: str
    reason: str
    review_scope: str


@dataclass
class Selection:
    picks: list[Pick]
    population: int
    target_size: int
    suggested_statistical_size: int | None
    counts: dict = field(default_factory=dict)


def select(facts_by_loan: dict[str, dict], cfg: SamplingConfig, segments: list[str]) -> Selection:
    """1. Each loan gets one reason: the first rule it matches, in the config's priority order.
    2. The configured strategy decides how many loans each reason gets.
    3. Reasons are rendered from the templates; the same inputs always give the same sample."""
    pop = {lid: f for lid, f in facts_by_loan.items() if f.get("segment") in segments}
    groups = _group_by_first_match(pop, cfg)                  # rule name -> loans, riskiest first
    rng = random.Random(cfg.seed)
    chosen = SAMPLE_STRATEGIES.get(cfg.strategy.name)(groups, cfg, pop, rng)
    templates = {r.name: r.template for r in cfg.rules} | {"baseline": cfg.baseline.template}
    picks = [Pick(f"S-{i:03d}", lid, pop[lid]["segment"], rule, render(templates[rule], pop[lid]),
                  cfg.review_scope[pop[lid]["segment"]])
             for i, (lid, rule) in enumerate(sorted(chosen), 1)]
    counts: dict = {}
    for p in picks:
        counts.setdefault(p.rule, {}).setdefault(p.segment, 0)
        counts[p.rule][p.segment] += 1
    sc = cfg.size_calculator
    stat = statistical_size(len(pop), sc.confidence, sc.margin, sc.expected_defect_rate) if sc and pop else None
    return Selection(picks, len(pop), cfg.target_size, stat, counts)


def _group_by_first_match(pop: dict[str, dict], cfg: SamplingConfig) -> dict[str, list[str]]:
    cuts: dict[tuple, float] = {}
    groups: dict[str, list[str]] = {r.name: [] for r in cfg.rules}
    for lid in sorted(pop):
        f = pop[lid]
        for rule in cfg.rules:
            if rule.segments is not None and f.get("segment") not in rule.segments:
                continue
            rule_pop = [g for g in pop.values() if rule.segments is None or g.get("segment") in rule.segments]

            def top_cut(fld, pct, _pop=rule_pop, _rule=rule.name):
                key = (_rule, fld, pct)
                if key not in cuts:
                    vals = sorted((g[fld] for g in _pop if g.get(fld) is not None), reverse=True)
                    k = max(1, math.ceil(len(vals) * pct / 100))
                    cuts[key] = vals[k - 1] if vals else math.inf
                return cuts[key]

            if all(PREDICATES.get(p.op)(f.get(p.field), p.value, {"top_cut": top_cut, "field": p.field})
                   for p in rule.when):
                groups[rule.name].append(lid)
                break
    for rule in cfg.rules:
        sign = -1 if rule.sort_desc else 1
        groups[rule.name].sort(key=lambda lid: (pop[lid].get(rule.sort_by) is None,
                                                sign * float(pop[lid].get(rule.sort_by) or 0), lid))
    return groups


def _baseline(pop, taken: set, n: int, cfg: SamplingConfig, rng) -> list[str]:
    """Random loans no reason picked, spread across strata in proportion to their size."""
    rest = sorted(lid for lid in pop if lid not in taken)
    strata: dict[str, list[str]] = {}
    for lid in rest:
        strata.setdefault(str(pop[lid].get(cfg.baseline.stratify_by)), []).append(lid)
    shares = _largest_remainder({k: len(v) for k, v in strata.items()}, min(n, len(rest)))
    out = []
    for key in sorted(strata):
        out += rng.sample(strata[key], shares[key])
    return out


@SAMPLE_STRATEGIES.register("first_match")
def first_match(groups, cfg, pop, rng):
    """Reasons fill the sample in priority order, each up to its ceiling; random baseline fills the rest."""
    chosen: list[tuple[str, str]] = []
    for rule in cfg.rules:
        room = cfg.target_size - len(chosen)
        take = groups[rule.name][:max(0, min(room, rule.max_picks or room))]
        chosen += [(lid, rule.name) for lid in take]
    taken = {lid for lid, _ in chosen}
    chosen += [(lid, "baseline") for lid in _baseline(pop, taken, cfg.target_size - len(chosen), cfg, rng)]
    return chosen


@SAMPLE_STRATEGIES.register("floor_then_risk")
def floor_then_risk(groups, cfg, pop, rng):
    """Pass 1: every reason with candidates gets its floor (riskiest loans first), plus a baseline floor.
    Pass 2: the slots left go to the remaining candidates in priority order, each reason up to its ceiling.
    Any slots still empty go to random baseline loans."""
    st = cfg.strategy
    chosen: list[tuple[str, str]] = []
    used: dict[str, int] = {}
    for rule in cfg.rules:
        floor = rule.floor if rule.floor is not None else st.floor_per_reason
        ceiling = rule.max_picks if rule.max_picks is not None else len(groups[rule.name])
        take = groups[rule.name][:min(floor, ceiling)]
        chosen += [(lid, rule.name) for lid in take]
        used[rule.name] = len(take)
    if len(chosen) > cfg.target_size:
        raise ValueError(f"the floors add up to {len(chosen)} loans, more than the target of {cfg.target_size}")
    taken = {lid for lid, _ in chosen}
    base = _baseline(pop, taken, min(st.baseline_floor, cfg.target_size - len(chosen)), cfg, rng)
    chosen += [(lid, "baseline") for lid in base]
    taken |= set(base)
    for rule in cfg.rules:
        ceiling = rule.max_picks if rule.max_picks is not None else len(groups[rule.name])
        for lid in groups[rule.name][used[rule.name]:]:
            if len(chosen) >= cfg.target_size or used[rule.name] >= ceiling:
                break
            if lid not in taken:
                chosen.append((lid, rule.name))
                taken.add(lid)
                used[rule.name] += 1
    chosen += [(lid, "baseline") for lid in _baseline(pop, taken, cfg.target_size - len(chosen), cfg, rng)]
    return chosen


def _largest_remainder(sizes: dict[str, int], total: int) -> dict[str, int]:
    whole = sum(sizes.values())
    if whole == 0:
        return {k: 0 for k in sizes}
    raw = {k: total * v / whole for k, v in sizes.items()}
    out = {k: min(sizes[k], int(r)) for k, r in raw.items()}
    for k in sorted(raw, key=lambda k: (raw[k] - int(raw[k]), k), reverse=True):
        if sum(out.values()) >= total:
            break
        if out[k] < sizes[k]:
            out[k] += 1
    return out


def write_sample_file(sel: Selection, path, note: str = "Review sample picked by the QC engine. Dummy loans only.") -> None:
    """Writes the sample in the format the pipeline already publishes to gold (loans), plus each pick's reason."""
    from pathlib import Path

    import yaml
    data = {"note": note, "loans": [p.loan_id for p in sel.picks],
            "picks": [{"sample_id": p.sample_id, "loan_id": p.loan_id, "segment": p.segment, "rule": p.rule,
                       "sample_reason": p.reason, "review_scope": p.review_scope} for p in sel.picks]}
    Path(path).write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True))
