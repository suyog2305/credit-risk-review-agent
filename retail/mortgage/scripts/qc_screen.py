"""Starts the reviewer screen on your laptop at http://127.0.0.1:8050 (dummy data, mock model by default).

    python scripts/qc_screen.py              # needs a cycle first: python scripts/qc.py run
"""
import asyncio
import sys
from contextlib import asynccontextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import uvicorn  # noqa: E402

from mqc.engine.web import create_app  # noqa: E402
from mqc.engine.wiring import connected_engine  # noqa: E402


async def main():
    from mqc.engine.outside import load_findings
    extra = [f["loan_id"] for f in load_findings(ROOT / "data/dummy_bank/outside_review/outside_reviewer_findings.csv")]
    async with connected_engine(extra_loans=extra) as engine:
        app = create_app(engine, uploads_dir=str(ROOT / "logs/uploads"))
        await uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=8050, log_level="info")).serve()


if __name__ == "__main__":
    asyncio.run(main())
