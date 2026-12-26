"""Append-only audit log: one JSON line per event, never edited."""
from __future__ import annotations

import json
import subprocess
import uuid
from datetime import datetime, timezone
from pathlib import Path

from mqc.config import REPO_ROOT


def code_version() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=REPO_ROOT,
                              capture_output=True, text=True, timeout=5).stdout.strip() or "uncommitted"
    except Exception:
        return "uncommitted"


class AuditLogger:
    def __init__(self, path: Path, run_id: str | None = None, component: str = "agent", extra_sink=None):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.run_id = run_id or f"run-{datetime.now(timezone.utc):%Y%m%dT%H%M%S}-{uuid.uuid4().hex[:6]}"
        self.component = component
        self.extra_sink = extra_sink     # e.g. Application Insights in Azure; the local file is always kept

    def log(self, event: str, **fields) -> dict:
        line = {"ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                "run_id": self.run_id, "component": self.component, "event": event, **fields}
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(line, default=str, sort_keys=True) + "\n")
        if self.extra_sink:
            self.extra_sink(line)
        return line


def app_insights_sink():
    """Sends each audit line to Application Insights through Azure Monitor OpenTelemetry.
    Needs APPLICATIONINSIGHTS_CONNECTION_STRING (demo-up writes it to .env.azure)."""
    import logging
    import os

    from azure.monitor.opentelemetry import configure_azure_monitor   # pip install ".[azure]"

    configure_azure_monitor(connection_string=os.environ["APPLICATIONINSIGHTS_CONNECTION_STRING"],
                            logger_name="mqc.audit")
    log = logging.getLogger("mqc.audit")
    log.setLevel(logging.INFO)
    return lambda line: log.info(json.dumps(line, default=str, sort_keys=True))


def make_audit(settings, run_id=None, component="agent"):
    sink = app_insights_sink() if settings.audit.sink == "app_insights" else None
    return AuditLogger(settings.path(settings.audit.path), run_id=run_id, component=component, extra_sink=sink)
