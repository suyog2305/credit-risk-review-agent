"""Traces a finding back to the source files it rests on.

For the newest finding on a loan in the audit log, every cited page is followed from
gold back through silver and bronze to the source system, with the fingerprint at each hop.

    python scripts/trace_finding.py LN-000052
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from mqc.pipeline.lineage import trace  # noqa: E402
from mqc.storage.blobs import LocalBlobs  # noqa: E402


def latest_finding(audit_path: Path, loan_id: str) -> dict:
    found = [json.loads(l) for l in audit_path.read_text().splitlines()]
    found = [f for f in found if f["event"] == "finding" and f["loan_id"] == loan_id]
    if not found:
        raise SystemExit(f"No finding for {loan_id} in {audit_path}")
    return found[-1]


def trace_finding(loan_id: str, audit_path: Path = ROOT / "logs/audit.jsonl",
                  lineage_root: Path = ROOT / "lake/lineage") -> list[dict]:
    f = latest_finding(audit_path, loan_id)
    store = LocalBlobs(lineage_root)
    out = []
    for doc in dict.fromkeys(c["doc_id"] for c in f["citations"]):
        target = f"gold:loans/{loan_id}/documents/{doc}.pages.json"
        for path in trace(store, target):
            out.append({"doc_id": doc, "target": target, "hops": path,
                        "source": path[-1]["from"] if path else None})
    return out


if __name__ == "__main__":
    loan = sys.argv[1] if len(sys.argv) > 1 else "LN-000052"
    for t in trace_finding(loan):
        print(f"\n{t['doc_id']}  (finding cites this document)")
        for h in t["hops"]:
            print(f"  {h['step']:<8} {h['to']}\n           <- {h['from']}  [{h['from_sha256'][:12]}]")
        print(f"  SOURCE   {t['source']}")
