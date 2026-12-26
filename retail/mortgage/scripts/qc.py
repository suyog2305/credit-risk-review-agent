"""QC engine command line. Free to run: mock model, local files, no cloud.

    python scripts/qc.py sample                      # show the sample and the reason for each pick
    python scripts/qc.py sample --write out.yaml     # also write it as a sample file
    python scripts/qc.py run                         # run a full cycle and print the summary
    python scripts/qc.py summary --cycle CYC-...     # summary of a stored cycle
    python scripts/qc.py report --write report.csv   # dashboard numbers (JSON, or CSV by file name)
    python scripts/qc.py outside                     # compare a dummy outside reviewer's results with ours
    python scripts/qc.py run --audit-type trid       # other audit types: pre_funding, hmda, trid
    python scripts/qc_screen.py                      # reviewer screen at http://127.0.0.1:8050
"""
import argparse
import asyncio
import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from mqc.engine.cli import main  # noqa: E402

p = argparse.ArgumentParser()
p.add_argument("command", choices=["sample", "run", "summary", "report", "outside"])
p.add_argument("--settings", default=None)
p.add_argument("--audit-type", default="post_closing")
p.add_argument("--review-date", default="2026-11-30")
p.add_argument("--write", default=None, help="sample or report: also write to this file")
p.add_argument("--cycle", default=None, help="summary: the cycle id")
p.add_argument("--no-judgment", action="store_true", help="run: rule tests only")
a = p.parse_args()
settings = str((ROOT / a.settings).resolve()) if a.settings else None
out = asyncio.run(main(a.command, settings, a.audit_type, date.fromisoformat(a.review_date), a.write, a.cycle,
                       not a.no_judgment))
print(json.dumps(out, indent=2, default=str))
