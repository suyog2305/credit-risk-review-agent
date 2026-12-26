import asyncio
import hashlib
import json
import socket
import threading
import time
import urllib.error
import urllib.request

import pytest
import uvicorn
import yaml

from mqc.config import REPO_ROOT, DEFAULT_SETTINGS, load_settings
from mqc.mock_bank.los_api import build_app
from mqc.mock_bank.servicing import export
from mqc.pipeline.lineage import trace
from mqc.pipeline.run import Lake, LosClient, run
from mqc.runner import review
from mqc.secrets import get_secret
from mqc.sources.gold import GoldSource
from mqc.storage.blobs import AzureBlobs, LocalBlobs

DATA = REPO_ROOT / "data/dummy_bank"


def _free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


@pytest.fixture(scope="module")
def los_url():
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(build_app(), host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    while not server.started:
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True


@pytest.fixture(scope="module")
def lake(tmp_path_factory, los_url):
    root = tmp_path_factory.mktemp("lake")
    export()
    result = run(Lake.local(root), LosClient(los_url), DATA / "documents", DATA / "servicing", DATA / "sample.yaml")
    assert result["loans_ingested"] == 121 and result["loans_published"] == 10
    return root


def test_local_blobs_refuse_paths_outside_the_store(tmp_path):
    b = LocalBlobs(tmp_path)
    b.write_bytes("gold/a.json", b"{}")
    assert b.list("gold/") == ["gold/a.json"]
    with pytest.raises(ValueError):
        b.read_bytes("../secret.txt")


class FakeContainer:
    def __init__(self): self.blobs = {}
    def upload_blob(self, name, data, overwrite=False): self.blobs[name] = data
    def download_blob(self, name): return type("D", (), {"readall": lambda s: self.blobs[name]})()
    def get_blob_client(self, name): return type("B", (), {"exists": lambda s: name in self.blobs})()
    def list_blobs(self, name_starts_with=""):
        return [type("P", (), {"name": n})() for n in self.blobs if n.startswith(name_starts_with)]


def test_azure_blobs_talk_to_a_container():
    b = AzureBlobs("https://example.invalid", "gold", container_client=FakeContainer())
    b.write_bytes("sample.yaml", b"loans: [LN-1]")
    assert b.exists("sample.yaml") and b.read_text("sample.yaml") == "loans: [LN-1]" and b.list() == ["sample.yaml"]


def test_los_api_needs_token_when_set(monkeypatch, los_url):
    monkeypatch.setenv("MOCK_LOS_TOKEN", "t0ken")
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(los_url + "/loans")
    assert e.value.code == 401
    raw, _ = LosClient(los_url, "t0ken").get("/loans/LN-000052")
    assert json.loads(raw)["loan"]["loan_id"] == "LN-000052"


def test_gold_has_no_borrower_contact_details(lake):
    loan = GoldSource(LocalBlobs(lake / "gold")).loan_row("LN-000052")
    assert loan["loan_id"] == "LN-000052" and "borrower_name" not in loan and "property_address" not in loan
    assert loan["servicing_as_of"] == "2026-11-30"


def test_finding_traces_back_to_the_source_file(lake):
    paths = trace(LocalBlobs(lake / "lineage"), "gold:loans/LN-000052/documents/application.pages.json")
    hops = paths[0]
    assert [h["step"] for h in hops] == ["publish", "clean", "ingest"]
    assert hops[-1]["from"] == "mock-docstore:LN-000052/application.pdf"
    source = (DATA / "documents/LN-000052/application.pdf").read_bytes()
    assert hops[-1]["from_sha256"] == hashlib.sha256(source).hexdigest()


def test_agent_reads_gold_and_still_catches_the_red_flag(lake, tmp_path):
    data = yaml.safe_load(DEFAULT_SETTINGS.with_name("settings.gold.yaml").read_text())
    data["storage"]["gold_root"] = str(lake / "gold")
    data["audit"]["path"] = str(tmp_path / "audit.jsonl")
    p = tmp_path / "s.yaml"; p.write_text(yaml.safe_dump(data))
    findings, _, _ = asyncio.run(review(["LN-000052", "LN-000009"], p, "in_process"))
    assert [f["result"] for f in findings] == ["fail", "pass"]


def test_search_tool_finds_the_income_page(settings):
    from mqc.audit.logger import AuditLogger
    from mqc.sources.local_folder import make_source
    from mqc.tools.service import LoanToolService
    svc = LoanToolService(settings, make_source(settings), AuditLogger(settings.path(settings.audit.path)))
    hits = svc.search_pages("LN-000052", "total monthly income")
    assert (hits[0]["doc_id"], hits[0]["page"]) == ("application", 2)


def test_env_secrets_and_azure_settings(monkeypatch):
    monkeypatch.setenv("AZURE_STORAGE_ACCOUNT_URL", "https://mqcstexample.blob.core.windows.net/")
    monkeypatch.setenv("AZURE_KEY_VAULT_URL", "https://mqc-kv-example.vault.azure.net/")
    s = load_settings(DEFAULT_SETTINGS.with_name("settings.azure.yaml"))
    assert s.storage.adapter == "azure_blob" and s.secrets.source == "key_vault"
    local = load_settings(DEFAULT_SETTINGS)
    monkeypatch.setenv("SOME_TEST_SECRET", "x")
    assert get_secret(local, "SOME_TEST_SECRET") == "x"
