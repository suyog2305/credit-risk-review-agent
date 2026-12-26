"""A tiny 'blob store' interface with two backends, so the same code reads and writes
a local folder today and an Azure storage container later.

Blob storage holds files ('blobs') by name, like 'loans/LN-000052/loan.json'.
"""
from __future__ import annotations

from pathlib import Path


class LocalBlobs:
    def __init__(self, root: Path):
        self.root = Path(root).resolve()

    def _p(self, name: str) -> Path:
        p = (self.root / name).resolve()
        if p != self.root and self.root not in p.parents:
            raise ValueError("blob name points outside the store")
        return p

    def read_bytes(self, name: str) -> bytes:
        return self._p(name).read_bytes()

    def read_text(self, name: str) -> str:
        return self.read_bytes(name).decode("utf-8")

    def exists(self, name: str) -> bool:
        return self._p(name).is_file()

    def write_bytes(self, name: str, data: bytes) -> None:
        p = self._p(name)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)

    def list(self, prefix: str = "") -> list[str]:
        base = self.root
        return sorted(str(f.relative_to(base)).replace("\\", "/") for f in base.rglob("*")
                      if f.is_file() and str(f.relative_to(base)).replace("\\", "/").startswith(prefix))


class AzureBlobs:
    """One Azure storage container. Signs in with DefaultAzureCredential: your 'az login'
    on a laptop, or the app's managed identity in Azure. No keys or connection strings."""

    def __init__(self, account_url: str, container: str, container_client=None):
        if container_client is None:
            from azure.identity import DefaultAzureCredential      # pip install ".[azure]"
            from azure.storage.blob import ContainerClient
            container_client = ContainerClient(account_url, container, credential=DefaultAzureCredential())
        self.c = container_client

    def read_bytes(self, name: str) -> bytes:
        return self.c.download_blob(name).readall()

    def read_text(self, name: str) -> str:
        return self.read_bytes(name).decode("utf-8")

    def exists(self, name: str) -> bool:
        return self.c.get_blob_client(name).exists()

    def write_bytes(self, name: str, data: bytes) -> None:
        self.c.upload_blob(name, data, overwrite=True)

    def list(self, prefix: str = "") -> list[str]:
        return sorted(b.name for b in self.c.list_blobs(name_starts_with=prefix))
