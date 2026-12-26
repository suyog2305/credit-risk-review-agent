"""Audit entries: one per node run (node, time, model, prompt version, input hash, output summary)."""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone

from creditlens.agents.prompts import PROMPT_VERSION


def node_audit(node: str, summary: str) -> dict:
    """Audit entry for a deterministic node, which has no model or prompt."""
    return {"node": node, "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"), "summary": summary}


def audit_entry(node: str, client, inputs: str, summary: str) -> dict:
    return {
        "node": node,
        "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "model": f"{client.provider}:{client.model_id}",
        "prompt_version": PROMPT_VERSION,
        "inputs_hash": hashlib.sha256(inputs.encode("utf-8")).hexdigest()[:16],
        "summary": summary,
    }
