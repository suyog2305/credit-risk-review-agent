"""Mock servicing platform: writes the nightly servicing extract as a CSV file,
the way a servicing system drops a file into a landing folder."""
from __future__ import annotations

import csv
from pathlib import Path

from mqc.config import REPO_ROOT
from mqc.sources.local_folder import LocalFolderSource

FIELDS = ["loan_id", "as_of_date", "current_upb", "scheduled_payment", "dpd", "next_due_date",
          "last_payment_date", "last_payment_amount", "payment_history_12m", "accrual_status"]


def export(out_dir: Path = REPO_ROOT / "data/dummy_bank/servicing") -> Path:
    src = LocalFolderSource(REPO_ROOT / "data/dummy_bank/loan_tape/dummy_loan_tape_v1.xlsx",
                            REPO_ROOT / "data/dummy_bank/documents")
    src.loan_row("")
    rows = list(src._rows.values())
    as_of = rows[0]["tape_as_of_date"]
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"servicing_extract_{str(as_of).replace('-', '')}.csv"
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, FIELDS)
        w.writeheader()
        for r in rows:
            w.writerow({k: (as_of if k == "as_of_date" else r.get(k)) for k in FIELDS})
    return path


if __name__ == "__main__":
    print(export())
