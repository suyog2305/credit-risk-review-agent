"""Lineage: a record of every hop data takes, so any finding can be traced back to the
source file it came from. Each line says: this object came from that object, with both
fingerprints (SHA-256 hashes), in which pipeline run."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

NAME = "lineage.jsonl"


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class Lineage:
    def __init__(self, store, run_id: str):
        self.store, self.run_id, self.buffer = store, run_id, []

    def hop(self, step: str, src: str, src_sha: str, dst: str, dst_sha: str):
        self.buffer.append({"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"), "run_id": self.run_id,
                            "step": step, "from": src, "from_sha256": src_sha, "to": dst, "to_sha256": dst_sha})

    def flush(self):
        old = self.store.read_text(NAME) if self.store.exists(NAME) else ""
        new = "".join(json.dumps(r, sort_keys=True) + "\n" for r in self.buffer)
        self.store.write_bytes(NAME, (old + new).encode("utf-8"))
        self.buffer = []


def load(store) -> list[dict]:
    return [json.loads(l) for l in store.read_text(NAME).splitlines()] if store.exists(NAME) else []


def trace(store, target: str) -> list[list[dict]]:
    """Walks back from a gold object to its sources. Returns every path, newest run first."""
    edges = load(store)
    latest = {}
    for e in edges:                       # keep the newest hop into each object
        latest.setdefault(e["to"], []).append(e)
    paths = []

    def walk(node, path):
        ins = latest.get(node)
        if not ins:
            paths.append(path)
            return
        run = max(i["run_id"] for i in ins)
        for e in [i for i in ins if i["run_id"] == run]:
            walk(e["from"], path + [e])

    walk(target, [])
    return paths
