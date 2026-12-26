"""A local stand-in for SharePoint, answering the same Microsoft Graph requests the
SharePoint adapter makes, from the dummy document folders. No Microsoft 365 tenant needed.

Run:  PYTHONPATH=src python -m mqc.mock_bank.sharepoint_standin   (http://127.0.0.1:8702/v1.0)
It checks that a bearer token is sent (any value), the way Graph rejects unsigned requests.
"""
from __future__ import annotations

import base64
import os
from pathlib import Path

from starlette.applications import Starlette
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from mqc.config import REPO_ROOT

SITE, DRIVE, ROOT_FOLDER = "standin-site", "standin-drive", "LoanFiles"


def _id(rel: str) -> str:
    return base64.urlsafe_b64encode(rel.encode()).decode().rstrip("=")


def _rel(item_id: str) -> str:
    return base64.urlsafe_b64decode(item_id + "=" * (-len(item_id) % 4)).decode()


def build_app(library: Path = REPO_ROOT / "data/dummy_bank/documents", page_size: int = 3) -> Starlette:
    library = Path(library).resolve()

    def authorised(request) -> bool:
        return request.headers.get("authorization", "").startswith("Bearer ")

    async def children(request):
        if not authorised(request):
            return JSONResponse({"error": {"code": "InvalidAuthenticationToken"}}, status_code=401)
        if request.path_params["site"] != SITE or request.path_params["drive"] != DRIVE:
            return JSONResponse({"error": {"code": "itemNotFound"}}, status_code=404)
        path = request.path_params["path"]
        if not path.startswith(ROOT_FOLDER + "/"):
            return JSONResponse({"error": {"code": "itemNotFound"}}, status_code=404)
        loan = path[len(ROOT_FOLDER) + 1:]
        folder = (library / loan).resolve()
        if library not in folder.parents or not folder.is_dir():
            return JSONResponse({"error": {"code": "itemNotFound"}}, status_code=404)
        files = sorted(folder.iterdir())
        skip = int(request.query_params.get("$skiptoken", 0))
        base = str(request.base_url).rstrip("/")
        value = [{"id": _id(f"{loan}/{f.name}"), "name": f.name, "size": f.stat().st_size,
                  "file": {"mimeType": "application/pdf" if f.suffix == ".pdf" else "application/json"},
                  "@microsoft.graph.downloadUrl": f"{base}/download/{_id(f'{loan}/{f.name}')}"}
                 for f in files[skip:skip + page_size]]
        body = {"value": value}
        if skip + page_size < len(files):
            body["@odata.nextLink"] = f"{request.url.remove_query_params('$skiptoken')}?$skiptoken={skip + page_size}"
        return JSONResponse(body)

    async def download(request):
        rel = _rel(request.path_params["item"])
        f = (library / rel).resolve()
        if library not in f.parents or not f.is_file():
            return Response(status_code=404)
        return Response(f.read_bytes(), media_type="application/octet-stream")

    return Starlette(routes=[
        Route("/v1.0/sites/{site}/drives/{drive}/root:/{path:path}:/children", children),
        Route("/download/{item}", download),
    ])


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(build_app(), host="127.0.0.1", port=int(os.environ.get("SHAREPOINT_STANDIN_PORT", 8702)))
