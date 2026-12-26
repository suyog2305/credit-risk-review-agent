import asyncio
import os
import socket
import subprocess
import sys
import time

import yaml

from mqc.config import DEFAULT_SETTINGS, REPO_ROOT
from mqc.runner import review


def _free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


def test_agent_over_http_mcp_server(tmp_path):
    port = _free_port()
    data = yaml.safe_load(DEFAULT_SETTINGS.read_text())
    data["audit"]["path"] = str(tmp_path / "audit.jsonl")
    data["tools"] = {"transport": "mcp_http", "url": f"http://127.0.0.1:{port}/mcp"}
    p = tmp_path / "s.yaml"; p.write_text(yaml.safe_dump(data))
    env = {**os.environ, "PYTHONPATH": str(REPO_ROOT / "src"), "MQC_SETTINGS": str(p),
           "MQC_ALLOWED_HOSTS": f"127.0.0.1:{port}"}
    srv = subprocess.Popen([sys.executable, "-m", "mqc.mcp_server.server", "--http", "--port", str(port)],
                           env=env, cwd=REPO_ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.2).close(); break
            except OSError:
                time.sleep(0.1)
        findings, _, audit = asyncio.run(review(["LN-000077"], p))
        assert findings[0]["result"] == "fail"
        lines = (tmp_path / "audit.jsonl").read_text()
        assert '"component": "mcp_server"' in lines and audit.run_id in lines   # server logged the client's run id
    finally:
        srv.terminate(); srv.wait(5)
