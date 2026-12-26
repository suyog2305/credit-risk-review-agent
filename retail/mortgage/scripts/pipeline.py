"""Runs the medallion pipeline: starts the mock loan system, then builds bronze, silver
and gold, with lineage.

    python scripts/pipeline.py                  # local folders under lake/
    python scripts/pipeline.py --target azure   # your Azure storage containers (after demo-up)
    python scripts/pipeline.py --docs sharepoint-standin   # documents from the local SharePoint stand-in
    python scripts/pipeline.py --docs sharepoint   # a real SharePoint library (needs SHAREPOINT_* in .env)
"""
import argparse
import os
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import uvicorn  # noqa: E402

from mqc.mock_bank.los_api import build_app  # noqa: E402
from mqc.mock_bank.servicing import export  # noqa: E402
from mqc.mock_bank import sharepoint_standin  # noqa: E402
from mqc.sources.docstores import GraphDocStore, LocalDocStore  # noqa: E402
from mqc.pipeline.run import Lake, LosClient, run  # noqa: E402


def serve_los(port: int, app=None) -> uvicorn.Server:
    server = uvicorn.Server(uvicorn.Config(app or build_app(), host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    while not server.started:
        time.sleep(0.05)
    return server


def make_docstore(kind: str):
    if kind == "local":
        return LocalDocStore(ROOT / "data/dummy_bank/documents"), None
    if kind == "sharepoint-standin":
        server = serve_los(8702, sharepoint_standin.build_app())
        return GraphDocStore(sharepoint_standin.SITE, sharepoint_standin.DRIVE,
                             base_url="http://127.0.0.1:8702/v1.0", token_provider=lambda: "standin"), server
    from mqc.config import load_dotenv
    load_dotenv()
    return GraphDocStore(os.environ["SHAREPOINT_SITE_ID"], os.environ["SHAREPOINT_DRIVE_ID"],
                         os.environ.get("SHAREPOINT_ROOT_FOLDER", "LoanFiles")), None


def main(lake_root: Path = ROOT / "lake", port: int = 8701, target: str = "local", docs: str = "local") -> dict:
    export()                                    # the servicing system drops its nightly file
    docstore, docs_server = make_docstore(docs)
    if target == "azure":
        from mqc.config import load_dotenv
        load_dotenv(ROOT / ".env.azure")
        lake = Lake.azure(os.environ["AZURE_STORAGE_ACCOUNT_URL"])
    else:
        lake = Lake.local(lake_root)
    server = serve_los(port)
    try:
        result = run(lake, LosClient(f"http://127.0.0.1:{port}"),
                     docstore, ROOT / "data/dummy_bank/servicing",
                     ROOT / "data/dummy_bank/sample.yaml")
    finally:
        server.should_exit = True
        if docs_server:
            docs_server.should_exit = True
    return result


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", choices=["local", "azure"], default="local")
    ap.add_argument("--docs", choices=["local", "sharepoint-standin", "sharepoint"], default="local")
    a = ap.parse_args()
    print(main(target=a.target, docs=a.docs))
