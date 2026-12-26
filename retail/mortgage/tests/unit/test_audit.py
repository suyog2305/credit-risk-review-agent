from mqc.audit.logger import AuditLogger


def test_writes_one_json_line_per_event(tmp_path):
    a = AuditLogger(tmp_path / "audit.jsonl")
    a.log("run_started", model_mode="mock")
    a.log("finding", loan_id="LN-1")
    lines = (tmp_path / "audit.jsonl").read_text().splitlines()
    assert len(lines) == 2 and '"event": "run_started"' in lines[0] and a.run_id in lines[1]
