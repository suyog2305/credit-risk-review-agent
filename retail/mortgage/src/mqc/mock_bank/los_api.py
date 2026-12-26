"""Mock loan origination system (stands in for an Encompass-like system).

A small web API over the dummy loan tape. The pipeline calls it like a real bank system.
Run:  PYTHONPATH=src python -m mqc.mock_bank.los_api   (serves http://127.0.0.1:8701)
If MOCK_LOS_TOKEN is set, callers must send  Authorization: Bearer <token>.
"""
from __future__ import annotations

import os

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from mqc.config import REPO_ROOT
from mqc.sources.local_folder import LocalFolderSource

TAPE = REPO_ROOT / "data/dummy_bank/loan_tape/dummy_loan_tape_v1.xlsx"


def build_app(tape=TAPE) -> Starlette:
    src = LocalFolderSource(tape, REPO_ROOT / "data/dummy_bank/documents")

    def _auth(request: Request):
        token = os.environ.get("MOCK_LOS_TOKEN")
        if token and request.headers.get("authorization") != f"Bearer {token}":
            return JSONResponse({"error": "unauthorised"}, status_code=401)
        return None

    async def list_loans(request):
        if (r := _auth(request)):
            return r
        src.loan_row("")  # loads the tape
        return JSONResponse({"system": "mock-los", "loans": sorted(src._rows)})

    async def get_loan(request):
        if (r := _auth(request)):
            return r
        row = src.loan_row(request.path_params["loan_id"])
        if row is None:
            return JSONResponse({"error": "not found"}, status_code=404)
        return JSONResponse({"system": "mock-los", "loan": row})

    return Starlette(routes=[Route("/loans", list_loans), Route("/loans/{loan_id}", get_loan)])


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(build_app(), host="127.0.0.1", port=int(os.environ.get("MOCK_LOS_PORT", 8701)))
