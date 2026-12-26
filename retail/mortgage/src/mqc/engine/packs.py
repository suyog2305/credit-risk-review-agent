"""Loads a QC pack, validates every file and every cross-reference, and fingerprints it.

The fingerprint (one hash over every file's hash) is stored with each cycle, so a review can
always be traced to the exact tests, thresholds, prompts and sample rules it used.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import yaml
from pydantic import ValidationError

from mqc.engine import models as m
from mqc.engine.registry import CHECKS, JUDGMENT_RUNNERS


class PackError(RuntimeError):
    pass


def _read(path: Path, model, what: str):
    if not path.exists():
        raise PackError(f"{what} not found: {path}")
    try:
        return model(**(yaml.safe_load(path.read_text()) or {}))
    except ValidationError as e:
        problems = "; ".join(f"{'.'.join(map(str, err['loc']))}: {err['msg']}" for err in e.errors())
        raise PackError(f"{what} {path.name} has problems: {problems}") from None


@dataclass
class AuditPlan:
    audit: m.AuditType
    sampling: m.SamplingConfig
    tests: list[tuple[str, m.TestEntry]]          # (segment, entry), all versions


@dataclass
class QCPack:
    root: Path
    manifest: m.PackManifest
    taxonomy: m.Taxonomy
    policy: m.Policy
    audits: dict[str, AuditPlan]
    file_hashes: dict[str, str] = field(default_factory=dict)

    @property
    def fingerprint(self) -> str:
        h = hashlib.sha256()
        for name in sorted(self.file_hashes):
            h.update(f"{name}:{self.file_hashes[name]}\n".encode())
        return h.hexdigest()[:16]

    def audit(self, name: str) -> AuditPlan:
        if name not in self.audits:
            raise PackError(f"unknown audit type '{name}'; pack has: {', '.join(sorted(self.audits))}")
        return self.audits[name]

    def policy_for(self, on: date) -> m.PolicyVersion:
        for v in self.policy.versions:
            if v.effective_from <= on and (v.effective_to is None or on <= v.effective_to):
                return v
        raise PackError(f"no version of policy '{self.policy.name}' is in force on {on}")

    def tests_for(self, audit_name: str, segment: str, on: date) -> list[m.TestEntry]:
        """The one version of each test in force on the review date, for this audit type and segment."""
        out = []
        for seg, t in self.audit(audit_name).tests:
            if seg == segment and audit_name in t.audit_types and t.effective_from <= on \
                    and (t.effective_to is None or on <= t.effective_to):
                out.append(t)
        return sorted(out, key=lambda t: _test_sort_key(t.id))


def _test_sort_key(test_id: str):
    head = "".join(c for c in test_id if c.isalpha())
    num = "".join(c for c in test_id if c.isdigit())
    return head, int(num or 0)


def load_pack(root: str | Path, check_plugins: bool = True) -> QCPack:
    root = Path(root)
    hashes: dict[str, str] = {}

    def read(rel: str, model, what: str):
        p = root / rel
        obj = _read(p, model, what)
        hashes[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
        return obj

    manifest = read("pack.yaml", m.PackManifest, "Pack manifest")
    taxonomy = read(manifest.taxonomy, m.Taxonomy, "Taxonomy")
    policy = read(manifest.policy, m.Policy, "Policy")
    audits: dict[str, AuditPlan] = {}
    problems: list[str] = []
    rating = read(manifest.rating_table, m.RatingTable, "Rating table") if manifest.rating_table else None
    memo = read(manifest.memo_template, m.MemoTemplate, "Memo template") if manifest.memo_template else None
    if rating:
        codes = {g.code for g in rating.scale}
        problems += [f"rating rule '{r.name}': grade {r.at_least} is not on the scale"
                     for r in rating.rules if r.at_least not in codes]
    if memo and not (root / "prompts" / f"{memo.prompt_version}.md").exists():
        problems.append(f"memo prompt '{memo.prompt_version}' not found in prompts/")
    for rel in manifest.audit_types:
        audit = read(rel, m.AuditType, "Audit type")
        sampling = read(audit.sampling, m.SamplingConfig, "Sampling config")
        tests: list[tuple[str, m.TestEntry]] = []
        for crel in audit.catalogues:
            cat = read(crel, m.Catalogue, "Catalogue")
            if cat.segment not in audit.segments:
                problems.append(f"{crel}: segment '{cat.segment}' is not in audit type '{audit.name}'")
            tests += [(cat.segment, t) for t in cat.tests]
        for seg in audit.segments:
            if seg not in sampling.review_scope:
                problems.append(f"{audit.sampling}: no review_scope for segment '{seg}'")
        audits[audit.name] = AuditPlan(audit, sampling, tests)

    # cross-checks: taxonomy, plug-ins, overlapping versions of one test
    by_id: dict[tuple[str, str], list[m.TestEntry]] = {}
    for plan in audits.values():
        for seg, t in plan.tests:
            by_id.setdefault((seg, t.id), []).append(t)
            if t.severity not in taxonomy.severities:
                problems.append(f"{t.id}: severity '{t.severity}' is not in the taxonomy")
            if t.category not in taxonomy.categories:
                problems.append(f"{t.id}: category '{t.category}' is not in the taxonomy")
            elif t.subcategory not in taxonomy.categories[t.category]:
                problems.append(f"{t.id}: subcategory '{t.subcategory}' is not under '{t.category}'")
            if check_plugins and t.check and t.check not in CHECKS:
                problems.append(f"{t.id}: check '{t.check}' is not registered")
            if check_plugins and t.runner and t.runner not in JUDGMENT_RUNNERS:
                problems.append(f"{t.id}: runner '{t.runner}' is not registered")
            if t.runner == "extract_and_check":
                pv = t.prompt_version or "extract_fields_v1"
                if not (root / "prompts" / f"{pv}.md").exists():
                    problems.append(f"{t.id}: prompt '{pv}' not found in prompts/")
                for c in t.params.get("compute", []):
                    from mqc.engine.compute import COMPUTE
                    if c["fn"] not in COMPUTE:
                        problems.append(f"{t.id}: computed value '{c['fn']}' is not registered")
            for c in t.params.get("applies_when", []) + t.params.get("require", []):
                from mqc.engine.conditions import OPS
                for cc in [c] + c.get("when", []):
                    if cc.get("op") not in OPS:
                        problems.append(f"{t.id}: condition operator '{cc.get('op')}' is not registered")
    for (seg, tid), versions in by_id.items():
        uniq = {v.version: v for v in versions}.values()
        try:
            m._check_no_overlap([(str(v.version), v.effective_from, v.effective_to) for v in uniq],
                                f"test {tid} ({seg})")
        except ValueError as e:
            problems.append(str(e))
    if problems:
        raise PackError("QC pack has problems: " + "; ".join(problems))
    return QCPack(root, manifest, taxonomy, policy, audits, hashes)
