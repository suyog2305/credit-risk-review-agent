from types import SimpleNamespace

from mqc.audit.logger import AuditLogger
from mqc.config import DEFAULT_SETTINGS, load_bank_models, load_settings
from mqc.llm.router import ModelRouter


class FakeCompletions:
    def create(self, **kw):
        assert kw["response_format"]["json_schema"]["strict"] is True
        msg = SimpleNamespace(content='{"fields": []}')
        return SimpleNamespace(choices=[SimpleNamespace(message=msg, finish_reason="stop")],
                               usage=SimpleNamespace(prompt_tokens=100, completion_tokens=7))


def test_openai_settings_route_to_openai(monkeypatch, tmp_path):
    monkeypatch.setenv("OPENAI_MODEL", "test-model")
    s = load_settings(DEFAULT_SETTINGS.with_name("settings.openai.yaml"))
    bank = load_bank_models(s)
    assert s.model_mode == "live"
    assert bank.profiles[bank.steps["extract_income"]].provider == "openai"
    router = ModelRouter(s, bank, AuditLogger(tmp_path / "a.jsonl"))
    router._oa = SimpleNamespace(chat=SimpleNamespace(completions=FakeCompletions()))
    res = router.ask("extract_income", system="s", user="u", schema={"type": "object"},
                     loan_id="LN-1", prompt_version="v1")
    assert res.provider == "openai" and res.model == "test-model" and res.input_tokens == 100
