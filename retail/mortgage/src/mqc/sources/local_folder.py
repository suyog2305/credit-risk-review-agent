"""Local folder adapter: reads the dummy tape and the per-loan PDF folders on disk."""
from __future__ import annotations

import json
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path

import openpyxl
from pypdf import PdfReader


class LocalFolderSource:
    def __init__(self, loan_tape: Path, documents_root: Path):
        self.loan_tape = Path(loan_tape)
        self.documents_root = Path(documents_root).resolve()
        self._rows: dict[str, dict] | None = None
        self.sample_file = None

    def _load_tape(self) -> dict[str, dict]:
        wb = openpyxl.load_workbook(self.loan_tape, read_only=True, data_only=True)
        ws = wb["Loan_Tape"]
        rows = ws.iter_rows(values_only=True)
        header = [str(h) for h in next(rows)]
        out = {}
        for r in rows:
            rec = dict(zip(header, r))
            if rec.get("loan_id"):
                out[rec["loan_id"]] = {k: (v.date().isoformat() if isinstance(v, datetime)
                                           else v.isoformat() if isinstance(v, date) else v)
                                       for k, v in rec.items()}
        wb.close()
        return out

    def sample_loans(self) -> list[str]:
        import yaml
        return yaml.safe_load(Path(self.sample_file).read_text())["loans"]

    def loan_row(self, loan_id: str) -> dict | None:
        if self._rows is None:
            self._rows = self._load_tape()
        return self._rows.get(loan_id)

    def _loan_dir(self, loan_id: str) -> Path:
        d = (self.documents_root / loan_id).resolve()
        if self.documents_root not in d.parents:
            raise ValueError("loan_id points outside the document store")
        return d

    def document_index(self, loan_id: str) -> list[dict]:
        idx = self._loan_dir(loan_id) / "index.json"
        if not idx.exists():
            return []
        return json.loads(idx.read_text())["documents"]

    def page_texts(self, loan_id: str, doc_id: str) -> list[str]:
        doc = next((d for d in self.document_index(loan_id) if d["doc_id"] == doc_id), None)
        if doc is None:
            raise KeyError(f"{doc_id} not found for {loan_id}")
        return _read_pdf(str(self._loan_dir(loan_id) / doc["file"]))


@lru_cache(maxsize=256)
def _read_pdf(path: str) -> list[str]:
    return [p.extract_text() or "" for p in PdfReader(path).pages]


def make_source(settings):
    st = settings.storage
    if st.adapter == "local_folder":
        src = LocalFolderSource(settings.path(st.loan_tape), settings.path(st.documents_root))
        src.sample_file = settings.path(st.sample_file)
        return src
    if st.adapter == "gold_local":
        from mqc.sources.gold import GoldSource
        from mqc.storage.blobs import LocalBlobs
        return GoldSource(LocalBlobs(settings.path(st.gold_root)))
    if st.adapter == "azure_blob":
        from mqc.sources.gold import GoldSource
        from mqc.storage.blobs import AzureBlobs
        return GoldSource(AzureBlobs(st.account_url, st.container))
    raise NotImplementedError(f"Storage adapter '{settings.storage.adapter}' arrives in a later phase")
