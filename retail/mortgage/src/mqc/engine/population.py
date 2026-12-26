"""Population sources: where the engine reads the whole loan tape for sampling and the population scan.

A new source (the bank's real loan system, a data-lake table) is one registered class.
"""
from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from typing import Protocol

import openpyxl

from mqc.engine.registry import POPULATIONS


class PopulationSource(Protocol):
    def rows(self) -> dict[str, dict]: ...


class ExcelTape:
    def __init__(self, path: Path, sheet: str = "Loan_Tape"):
        self.path, self.sheet = Path(path), sheet

    def rows(self) -> dict[str, dict]:
        wb = openpyxl.load_workbook(self.path, read_only=True, data_only=True)
        try:
            it = wb[self.sheet].iter_rows(values_only=True)
            header = [str(h) for h in next(it)]
            out = {}
            for r in it:
                rec = dict(zip(header, r))
                if rec.get("loan_id"):
                    out[rec["loan_id"]] = {k: (v.date().isoformat() if isinstance(v, datetime)
                                               else v.isoformat() if isinstance(v, date) else v)
                                           for k, v in rec.items()}
            return out
        finally:
            wb.close()


@POPULATIONS.register("excel_tape")
def _excel(settings, cfg):
    if not cfg.path:
        raise ValueError("population adapter excel_tape needs 'path'")
    return ExcelTape(settings.path(cfg.path))


class InMemory:
    def __init__(self, rows: dict[str, dict]):
        self._rows = rows

    def rows(self) -> dict[str, dict]:
        return self._rows
