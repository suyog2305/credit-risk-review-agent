import socket
import threading
import time

import pytest
import uvicorn

from mqc.config import REPO_ROOT
from mqc.mock_bank import sharepoint_standin as sp
from mqc.mock_bank.servicing import export
from mqc.pipeline.lineage import trace
from mqc.pipeline.run import Lake, LosClient, run
from mqc.mock_bank.los_api import build_app as los_app
from mqc.sources.docstores import GraphDocStore
from mqc.sources.gold import GoldSource
from mqc.storage.blobs import LocalBlobs

DATA = REPO_ROOT / "data/dummy_bank"


def _serve(app):
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    while not server.started:
        time.sleep(0.05)
    return server, f"http://127.0.0.1:{port}"


@pytest.fixture(scope="module")
def standin():
    server, url = _serve(sp.build_app(page_size=2))     # small pages, so paging is exercised
    yield url
    server.should_exit = True


def test_graph_adapter_lists_and_downloads_with_paging(standin):
    store = GraphDocStore(sp.SITE, sp.DRIVE, base_url=f"{standin}/v1.0", token_provider=lambda: "x")
    names = [n for n, _ in store.list_files("LN-000052")]
    assert names == sorted(names) and {"application.pdf", "index.json", "paystub.pdf", "w2_2022.pdf", "w2_2023.pdf"} <= set(names)
    assert store.read("LN-000052", "paystub.pdf") == (DATA / "documents/LN-000052/paystub.pdf").read_bytes()


def test_standin_rejects_requests_without_a_token_and_unknown_libraries(standin):
    import urllib.error
    import urllib.request
    url = f"{standin}/v1.0/sites/{sp.SITE}/drives/{sp.DRIVE}/root:/LoanFiles/LN-000052:/children"
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(url)
    assert e.value.code == 401
    wrong = GraphDocStore(sp.SITE, "wrong-drive", base_url=f"{standin}/v1.0", token_provider=lambda: "x")
    with pytest.raises(urllib.error.HTTPError):
        wrong.list_files("LN-000052")


def test_pipeline_pulls_documents_from_sharepoint_with_lineage(standin, tmp_path):
    export()
    los, los_url = _serve(los_app())
    try:
        docs = GraphDocStore(sp.SITE, sp.DRIVE, base_url=f"{standin}/v1.0", token_provider=lambda: "x")
        run(Lake.local(tmp_path), LosClient(los_url), docs, DATA / "servicing", DATA / "sample.yaml")
    finally:
        los.should_exit = True
    assert GoldSource(LocalBlobs(tmp_path / "gold")).page_texts("LN-000052", "application")[1].count("Total monthly income")
    hops = trace(LocalBlobs(tmp_path / "lineage"), "gold:loans/LN-000052/documents/application.pages.json")[0]
    assert hops[-1]["from"].startswith("sharepoint:LoanFiles/LN-000052/application.pdf#")
