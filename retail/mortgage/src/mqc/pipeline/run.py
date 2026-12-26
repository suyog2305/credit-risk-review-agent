"""The medallion pipeline: mock bank systems -> bronze -> silver -> gold.

bronze: raw copies, exactly as each source sent them, never edited
silver: cleaned to the data dictionary (one date format, servicing merged, PDF pages as text)
gold:   what the agents read (review sample, loan fields without contact details, page text)

In Azure, Data Factory does the copies into bronze; this same Python does silver and gold.
Run locally:  PYTHONPATH=src python scripts/pipeline.py
"""
from __future__ import annotations

import csv
import io
import json
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import yaml
from pypdf import PdfReader

from mqc.pipeline.lineage import Lineage, sha256

DOC_TYPES = {"application": "application", "paystub": "paystub", "w2": "w2"}   # source type -> data dictionary type;
# other types (the QC engine's loan file documents) keep their own names
PII = {"borrower_name", "property_address", "property_city", "property_zip"}     # kept out of gold
NUMERIC = {"current_upb", "scheduled_payment", "last_payment_amount", "dpd"}


class LosClient:
    """Talks to the mock loan origination system's web API."""

    def __init__(self, base_url: str, token: str | None = None):
        self.base, self.token = base_url.rstrip("/"), token

    def get(self, path: str) -> tuple[bytes, str]:
        req = urllib.request.Request(self.base + path)
        if self.token:
            req.add_header("Authorization", f"Bearer {self.token}")
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.read(), self.base + path


class Lake:
    """One blob store per layer: local folders now, Azure containers later."""

    def __init__(self, bronze, silver, gold, lineage):
        self.bronze, self.silver, self.gold, self.lineage = bronze, silver, gold, lineage

    @classmethod
    def azure(cls, account_url: str):
        """The same layers as Azure storage containers (created by infra/main.bicep)."""
        from mqc.storage.blobs import AzureBlobs
        return cls(*(AzureBlobs(account_url, layer) for layer in ("bronze", "silver", "gold", "lineage")))

    @classmethod
    def local(cls, root: Path):
        from mqc.storage.blobs import LocalBlobs
        return cls(*(LocalBlobs(Path(root) / layer) for layer in ("bronze", "silver", "gold", "lineage")))


def _put(store, layer, name, data, lin, step, src, src_sha):
    store.write_bytes(name, data)
    lin.hop(step, src, src_sha, f"{layer}:{name}", sha256(data))


def run(lake: Lake, los: LosClient, docstore, servicing_dir: Path, sample_file: Path) -> dict:
    """docstore: a folder path, or any document store from mqc.sources.docstores (e.g. SharePoint)."""
    run_id = f"pipe-{datetime.now(timezone.utc):%Y%m%dT%H%M%S}"
    day = run_id[5:13]
    lin = Lineage(lake.lineage, run_id)
    sample = yaml.safe_load(Path(sample_file).read_text())["loans"]

    # ---- bronze: copy from each source system, untouched
    raw_list, url = los.get("/loans")
    loan_ids = json.loads(raw_list)["loans"]
    for lid in loan_ids:
        raw, url = los.get(f"/loans/{lid}")
        _put(lake.bronze, "bronze", f"los/{day}/loans/{lid}.json", raw, lin, "ingest", f"mock-los:{url}", sha256(raw))
    if isinstance(docstore, (str, Path)):
        from mqc.sources.docstores import LocalDocStore
        docstore = LocalDocStore(Path(docstore))
    for lid in sample:
        for name, ref in docstore.list_files(lid):
            data = docstore.read(lid, name)
            _put(lake.bronze, "bronze", f"docstore/{day}/{lid}/{name}", data, lin, "ingest", ref, sha256(data))
    serv_file = sorted(Path(servicing_dir).glob("servicing_extract_*.csv"))[-1]
    serv_raw = serv_file.read_bytes()
    serv_name = f"servicing/{day}/{serv_file.name}"
    _put(lake.bronze, "bronze", serv_name, serv_raw, lin, "ingest", f"mock-servicing:{serv_file.name}", sha256(serv_raw))

    # ---- silver: clean to the data dictionary
    servicing = {r["loan_id"]: r for r in csv.DictReader(io.StringIO(serv_raw.decode()))}
    for lid in loan_ids:
        bname = f"los/{day}/loans/{lid}.json"
        braw = lake.bronze.read_bytes(bname)
        row = json.loads(braw)["loan"]
        s = servicing.get(lid, {})
        for k, v in s.items():                  # servicing is the source of truth for balances and payments
            if k not in ("loan_id", "as_of_date") and v != "":
                row[k] = float(v) if k in NUMERIC else v
        row["servicing_as_of"] = s.get("as_of_date")
        data = json.dumps(row, sort_keys=True, indent=1).encode()
        _put(lake.silver, "silver", f"loans/{lid}.json", data, lin, "clean", f"bronze:{bname}", sha256(braw))
        lin.hop("clean", f"bronze:{serv_name}", sha256(serv_raw), f"silver:loans/{lid}.json", sha256(data))
    for lid in sample:
        idx_name = f"docstore/{day}/{lid}/index.json"
        idx_raw = lake.bronze.read_bytes(idx_name)
        register = []
        for d in json.loads(idx_raw)["documents"]:
            pname = f"docstore/{day}/{lid}/{d['file']}"
            pdf = lake.bronze.read_bytes(pname)
            pages = [{"page": i, "text": p.extract_text() or ""}
                     for i, p in enumerate(PdfReader(io.BytesIO(pdf)).pages, start=1)]
            doc = {"loan_id": lid, "doc_id": d["doc_id"], "doc_type": DOC_TYPES.get(d["doc_type"], d["doc_type"]),
                   "tax_year": d.get("tax_year"), "source_sha256": sha256(pdf), "pages": pages}
            data = json.dumps(doc, indent=1).encode()
            _put(lake.silver, "silver", f"documents/{lid}/{d['doc_id']}.json", data, lin, "clean",
                 f"bronze:{pname}", sha256(pdf))
            register.append({k: doc[k] for k in ("doc_id", "doc_type", "tax_year")} | {"pages": len(pages)})
        data = json.dumps({"loan_id": lid, "documents": register}, indent=1).encode()
        _put(lake.silver, "silver", f"documents/{lid}/register.json", data, lin, "clean",
             f"bronze:{idx_name}", sha256(idx_raw))

    # ---- gold: what the agents read
    gs = yaml.safe_dump({"loans": sample}).encode()
    _put(lake.gold, "gold", "sample.yaml", gs, lin, "publish", f"config:{Path(sample_file).name}", sha256(gs))
    for lid in sample:
        sname = f"loans/{lid}.json"
        sraw = lake.silver.read_bytes(sname)
        loan = {k: v for k, v in json.loads(sraw).items() if k not in PII}
        _put(lake.gold, "gold", f"loans/{lid}/loan.json", json.dumps(loan, indent=1).encode(), lin, "publish",
             f"silver:{sname}", sha256(sraw))
        rname = f"documents/{lid}/register.json"
        rraw = lake.silver.read_bytes(rname)
        _put(lake.gold, "gold", f"loans/{lid}/documents/index.json", rraw, lin, "publish", f"silver:{rname}", sha256(rraw))
        for d in json.loads(rraw)["documents"]:
            dname = f"documents/{lid}/{d['doc_id']}.json"
            draw = lake.silver.read_bytes(dname)
            pages = {"doc_id": d["doc_id"], "pages": json.loads(draw)["pages"]}
            _put(lake.gold, "gold", f"loans/{lid}/documents/{d['doc_id']}.pages.json",
                 json.dumps(pages, indent=1).encode(), lin, "publish", f"silver:{dname}", sha256(draw))
    lin.flush()
    return {"run_id": run_id, "loans_ingested": len(loan_ids), "loans_published": len(sample)}
