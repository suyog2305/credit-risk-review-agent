"""Findings store: every result and every human decision, never overwritten.

Corrections are new rows: an L1 override, an L2 return, a responder's rebuttal or cure, and
the decision on it are each a 'decision' row pointing at the result. Triggers refuse any
UPDATE or DELETE, so the history can't be edited, even by mistake.

SQLite on the laptop; the same tables move to Azure SQL Database later.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

TABLES = {
    "cycle": """cycle_id TEXT PRIMARY KEY, audit_type TEXT NOT NULL, audit_version TEXT NOT NULL,
                review_date TEXT NOT NULL, pack_name TEXT NOT NULL, pack_version TEXT NOT NULL,
                pack_fingerprint TEXT NOT NULL, policy_version TEXT NOT NULL, sampling_version TEXT NOT NULL,
                population INTEGER NOT NULL, target_size INTEGER NOT NULL, suggested_size INTEGER,
                run_id TEXT, created_at TEXT NOT NULL""",
    "review": """review_id TEXT PRIMARY KEY, cycle_id TEXT NOT NULL REFERENCES cycle(cycle_id),
                 loan_id TEXT NOT NULL, segment TEXT NOT NULL, sample_id TEXT NOT NULL, sample_rule TEXT NOT NULL,
                 sample_reason TEXT NOT NULL, review_scope TEXT NOT NULL, created_at TEXT NOT NULL""",
    "test_result": """result_id TEXT PRIMARY KEY, cycle_id TEXT NOT NULL REFERENCES cycle(cycle_id),
                      review_id TEXT REFERENCES review(review_id), loan_id TEXT NOT NULL, scope TEXT NOT NULL,
                      test_id TEXT NOT NULL, test_version INTEGER NOT NULL, test_type TEXT NOT NULL,
                      outcome TEXT NOT NULL, severity TEXT NOT NULL, category TEXT NOT NULL,
                      subcategory TEXT NOT NULL, message TEXT, values_json TEXT, policy_version TEXT,
                      prompt_version TEXT, model TEXT, run_id TEXT, created_at TEXT NOT NULL""",
    "citation": """citation_id TEXT PRIMARY KEY, result_id TEXT NOT NULL REFERENCES test_result(result_id),
                   doc_id TEXT NOT NULL, page INTEGER NOT NULL, quote TEXT NOT NULL, field TEXT""",
    "decision": """decision_id TEXT PRIMARY KEY, review_id TEXT NOT NULL REFERENCES review(review_id),
                   result_id TEXT REFERENCES test_result(result_id), kind TEXT NOT NULL, actor TEXT NOT NULL,
                   reason TEXT NOT NULL, new_outcome TEXT, supersedes TEXT REFERENCES decision(decision_id),
                   created_at TEXT NOT NULL""",
    # memo versions: the engine's draft, then each L1 edit as a new version
    "memo": """memo_id TEXT PRIMARY KEY, review_id TEXT NOT NULL REFERENCES review(review_id), version INTEGER NOT NULL,
               author TEXT NOT NULL, suggested_rating_code INTEGER, suggested_rating_name TEXT,
               body_json TEXT NOT NULL, removed_json TEXT, model TEXT, supersedes TEXT, created_at TEXT NOT NULL""",
    # responses from the team that made the loan: a rebuttal or a cure, with any uploaded document
    "response": """response_id TEXT PRIMARY KEY, review_id TEXT NOT NULL REFERENCES review(review_id),
                   result_id TEXT NOT NULL REFERENCES test_result(result_id), kind TEXT NOT NULL, responder TEXT NOT NULL,
                   team TEXT NOT NULL, text TEXT NOT NULL, document_path TEXT, document_sha256 TEXT,
                   due_date TEXT, created_at TEXT NOT NULL""",
    # reverification orders (employment, assets, tax transcripts, appraisal field review); status changes are new rows
    "reverification": """event_id TEXT PRIMARY KEY, order_id TEXT NOT NULL, review_id TEXT NOT NULL REFERENCES review(review_id),
                         kind TEXT NOT NULL, status TEXT NOT NULL, vendor TEXT, result_json TEXT, discrepancy INTEGER,
                         created_at TEXT NOT NULL""",
    # corrective action plans tied to a defect category or test; progress updates are new rows
    "action_plan": """event_id TEXT PRIMARY KEY, plan_id TEXT NOT NULL, category TEXT, test_id TEXT, root_cause TEXT NOT NULL,
                      target_reduction_pct REAL NOT NULL, baseline_rate_pct REAL, owner TEXT NOT NULL, due_date TEXT NOT NULL,
                      training TEXT, status TEXT NOT NULL, note TEXT, created_at TEXT NOT NULL""",
    # an outside reviewer's results, loaded for comparison with ours
    "outside_finding": """outside_id TEXT PRIMARY KEY, cycle_id TEXT NOT NULL REFERENCES cycle(cycle_id), reviewer TEXT NOT NULL,
                          loan_id TEXT NOT NULL, test_id TEXT NOT NULL, outcome TEXT NOT NULL, note TEXT,
                          created_at TEXT NOT NULL""",
}

# Decision kinds, and the outcome each may set on a result. Kinds that set no outcome only record.
DECISION_KINDS = {
    "l1_agree": None,            # L1 agrees with the engine's result
    "l1_override": "any",        # L1 changes the outcome, with a reason
    "l2_agree": None,
    "l2_return": None,           # L2 sends the loan back to L1 with a note
    "response_rebuttal": None,   # the team that made the loan disputes a defect
    "response_cure": None,       # the team sends a document that fixes the defect
    "rebuttal_accepted": "pass",
    "rebuttal_rejected": None,
    "cure_accepted": "cured",
    "cure_rejected": None,
}
REVERIFICATION_KINDS = {"voe", "voa", "tax_transcript", "appraisal_field_review"}
OUTCOMES = {"pass", "fail", "not_applicable", "needs_review", "cured"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


class FindingsStore:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        if str(path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        # the reviewer screen serves requests from worker threads; one lock keeps every statement in turn
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.lock = threading.RLock()
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        for name, cols in TABLES.items():
            self.db.execute(f"CREATE TABLE IF NOT EXISTS {name} ({cols})")
            for op in ("UPDATE", "DELETE"):
                self.db.execute(f"""CREATE TRIGGER IF NOT EXISTS {name}_no_{op.lower()} BEFORE {op} ON {name}
                                    BEGIN SELECT RAISE(ABORT, '{name} is append-only'); END""")
        self.db.commit()

    # -- writes ------------------------------------------------------------------------------------
    def _insert(self, table: str, row: dict) -> dict:
        cols = ", ".join(row)
        with self.lock:
            self.db.execute(f"INSERT INTO {table} ({cols}) VALUES ({', '.join('?' * len(row))})", list(row.values()))
            self.db.commit()
        return row

    def add_cycle(self, **row) -> str:
        row = {"cycle_id": _id("CYC"), "created_at": _now(), **row}
        return self._insert("cycle", row)["cycle_id"]

    def add_review(self, **row) -> str:
        row = {"review_id": _id("REV"), "created_at": _now(), **row}
        return self._insert("review", row)["review_id"]

    def add_result(self, citations: list[dict] | None = None, values: dict | None = None, **row) -> str:
        if row["outcome"] not in OUTCOMES:
            raise ValueError(f"unknown outcome {row['outcome']}")
        row = {"result_id": _id("RES"), "created_at": _now(), "values_json": json.dumps(values or {}, default=str),
               **row}
        self._insert("test_result", row)
        for c in citations or []:
            self._insert("citation", {"citation_id": _id("CIT"), "result_id": row["result_id"], "doc_id": c["doc_id"],
                                      "page": int(c["page"]), "quote": c["quote"], "field": c.get("field")})
        return row["result_id"]

    def add_decision(self, review_id: str, kind: str, actor: str, reason: str, result_id: str | None = None,
                     new_outcome: str | None = None, supersedes: str | None = None) -> str:
        if kind not in DECISION_KINDS:
            raise ValueError(f"unknown decision kind '{kind}'")
        if not reason or not reason.strip():
            raise ValueError("every decision needs a written reason")
        allowed = DECISION_KINDS[kind]
        if allowed is None and new_outcome:
            raise ValueError(f"'{kind}' cannot change an outcome")
        if allowed == "any":
            if new_outcome not in OUTCOMES:
                raise ValueError(f"'{kind}' needs new_outcome, one of {sorted(OUTCOMES)}")
        elif allowed:
            new_outcome = allowed
        row = {"decision_id": _id("DEC"), "review_id": review_id, "result_id": result_id, "kind": kind,
               "actor": actor, "reason": reason, "new_outcome": new_outcome, "supersedes": supersedes,
               "created_at": _now()}
        return self._insert("decision", row)["decision_id"]

    # -- reads -------------------------------------------------------------------------------------
    def q(self, sql: str, *args) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.db.execute(sql, args)]

    def cycle(self, cycle_id: str) -> dict:
        rows = self.q("SELECT * FROM cycle WHERE cycle_id = ?", cycle_id)
        if not rows:
            raise KeyError(cycle_id)
        return rows[0]

    def reviews(self, cycle_id: str) -> list[dict]:
        return self.q("SELECT * FROM review WHERE cycle_id = ? ORDER BY sample_id", cycle_id)

    def results(self, cycle_id: str, scope: str | None = None) -> list[dict]:
        sql = "SELECT * FROM test_result WHERE cycle_id = ?" + (" AND scope = ?" if scope else "")
        rows = self.q(sql + " ORDER BY loan_id, test_id", *([cycle_id, scope] if scope else [cycle_id]))
        for r in rows:
            r["values"] = json.loads(r.pop("values_json") or "{}")
        return rows

    def citations(self, result_id: str) -> list[dict]:
        return self.q("SELECT doc_id, page, quote, field FROM citation WHERE result_id = ?", result_id)

    def effective_outcomes(self, cycle_id: str) -> dict[str, str]:
        """result_id -> outcome after the latest decision that sets one (override, accepted cure or rebuttal)."""
        out = {r["result_id"]: r["outcome"] for r in self.q(
            "SELECT result_id, outcome FROM test_result WHERE cycle_id = ?", cycle_id)}
        for d in self.q("""SELECT d.result_id, d.new_outcome FROM decision d JOIN review v USING (review_id)
                           WHERE v.cycle_id = ? AND d.new_outcome IS NOT NULL AND d.result_id IS NOT NULL
                           ORDER BY d.created_at, d.rowid""", cycle_id):
            out[d["result_id"]] = d["new_outcome"]
        return out

    def add_row(self, table: str, prefix: str, key: str = None, **row) -> str:
        """Generic append for the later tables (memo, response, reverification, action_plan, outside_finding)."""
        key = key or f"{table}_id"
        for k, v in list(row.items()):
            if isinstance(v, (dict, list)):
                row[k] = json.dumps(v, default=str)
        row = {key: _id(prefix), "created_at": _now(), **row}
        return self._insert(table, row)[key]

    def close(self):
        self.db.close()
