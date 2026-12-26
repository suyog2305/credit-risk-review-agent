"""Document stores the pipeline can pull loan files from. All are read-only.

- LocalDocStore:   a folder per loan (the mock imaged-document system)
- GraphDocStore:   a SharePoint document library, read through Microsoft Graph
Each returns (file name, source reference) pairs, and the bytes of one file.
"""
from __future__ import annotations

import json
import urllib.parse
import urllib.request
from pathlib import Path


class LocalDocStore:
    system = "mock-docstore"

    def __init__(self, root: Path):
        self.root = Path(root)

    def list_files(self, loan_id: str) -> list[tuple[str, str]]:
        return [(f.name, f"{self.system}:{loan_id}/{f.name}") for f in sorted((self.root / loan_id).iterdir())]

    def read(self, loan_id: str, name: str) -> bytes:
        return (self.root / loan_id / name).read_bytes()


class GraphDocStore:
    """A SharePoint document library with one folder per loan, read through Microsoft Graph.

    Microsoft Graph is Microsoft 365's web API. Read-only by design: this class only lists
    folders and downloads files. In a bank the app would be granted Sites.Selected, meaning
    read access to this one site and nothing else in the tenant.
    """
    system = "sharepoint"

    def __init__(self, site_id: str, drive_id: str, root_folder: str = "LoanFiles",
                 base_url: str = "https://graph.microsoft.com/v1.0", token_provider=None):
        self.site_id, self.drive_id, self.root_folder = site_id, drive_id, root_folder.strip("/")
        self.base = base_url.rstrip("/")
        self.token_provider = token_provider or _azure_token
        self._listing: dict[str, dict[str, dict]] = {}

    def _get_json(self, url: str) -> dict:
        req = urllib.request.Request(url)
        req.add_unredirected_header("Authorization", f"Bearer {self.token_provider()}")
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read())

    def _children(self, loan_id: str) -> dict[str, dict]:
        if loan_id not in self._listing:
            path = urllib.parse.quote(f"{self.root_folder}/{loan_id}")
            url = f"{self.base}/sites/{self.site_id}/drives/{self.drive_id}/root:/{path}:/children"
            items = {}
            while url:                                   # Graph returns results in pages
                page = self._get_json(url)
                for it in page.get("value", []):
                    if "file" in it:
                        items[it["name"]] = it
                url = page.get("@odata.nextLink")
            self._listing[loan_id] = items
        return self._listing[loan_id]

    def list_files(self, loan_id: str) -> list[tuple[str, str]]:
        return [(name, f"{self.system}:{self.root_folder}/{loan_id}/{name}#{it['id']}")
                for name, it in sorted(self._children(loan_id).items())]

    def read(self, loan_id: str, name: str) -> bytes:
        item = self._children(loan_id)[name]
        url = item.get("@microsoft.graph.downloadUrl")   # short-lived, already authorised link
        if url:
            with urllib.request.urlopen(url, timeout=60) as r:
                return r.read()
        req = urllib.request.Request(f"{self.base}/drives/{self.drive_id}/items/{item['id']}/content")
        req.add_unredirected_header("Authorization", f"Bearer {self.token_provider()}")
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.read()


def _azure_token() -> str:
    from azure.identity import DefaultAzureCredential     # pip install ".[azure]"
    return DefaultAzureCredential().get_token("https://graph.microsoft.com/.default").token
