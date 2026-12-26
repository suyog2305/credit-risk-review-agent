"""The one thin 'ask the model' layer every agent calls.

Agents name a step (e.g. extract_income), never a model. config/models.yaml maps each
step to a model profile, so swapping models or providers is a config change.
Every call logs tokens and an estimated cost, tagged with the loan, so cost per
review can be added up.
"""
from __future__ import annotations

import json
import time
from collections import defaultdict
from dataclasses import dataclass

from mqc.audit.logger import AuditLogger
from mqc.config import BankModels, Settings
from mqc.llm.mock import MockModel


@dataclass
class ModelResult:
    data: dict
    profile: str
    provider: str
    model: str
    input_tokens: int
    output_tokens: int
    est_cost_usd: float
    estimated_tokens: bool


class ModelRouter:
    def __init__(self, settings: Settings, bank: BankModels, audit: AuditLogger, mock: MockModel | None = None):
        self.settings, self.bank, self.audit = settings, bank, audit
        self.mock = mock or MockModel()
        self.usage = defaultdict(lambda: {"input_tokens": 0, "output_tokens": 0, "est_cost_usd": 0.0, "calls": 0})
        self._client = None
        self._oa = None

    def ask(self, step: str, *, system: str, user: str, schema: dict, loan_id: str,
            prompt_version: str, context: dict | None = None) -> ModelResult:
        profile_name = self.bank.steps[step]
        intended = self.bank.profiles[profile_name]
        live = self.settings.model_mode == "live"
        prof = intended if live else self.bank.profiles["mock"]
        t0 = time.perf_counter()
        if prof.provider == "mock":
            data = getattr(self.mock, step)(**(context or {}))
            tin, tout, est = (len(system) + len(user)) // 4, len(json.dumps(data)) // 4, True
        elif prof.provider == "anthropic":
            data, tin, tout = self._anthropic(prof, system, user, schema)
            est = False
        elif prof.provider == "openai":
            data, tin, tout = self._openai(prof, system, user, schema, step)
            est = False
        else:
            raise NotImplementedError(f"Provider '{prof.provider}' arrives in phase 2 (Azure)")
        price = intended.price_usd_per_mtok   # cost of the model this step would really use
        cost = round(tin / 1e6 * price["input"] + tout / 1e6 * price["output"], 6)
        u = self.usage[loan_id]
        u["input_tokens"] += tin; u["output_tokens"] += tout; u["est_cost_usd"] += cost; u["calls"] += 1
        self.audit.log("model_call", step=step, loan_id=loan_id, profile=profile_name,
                       provider=prof.provider, model=prof.model, intended_model=intended.model,
                       prompt_version=prompt_version, input_tokens=tin, output_tokens=tout,
                       tokens_estimated=est, est_cost_usd=cost,
                       ms=round((time.perf_counter() - t0) * 1000, 1))
        return ModelResult(data, profile_name, prof.provider, prof.model, tin, tout, cost, est)

    def _anthropic(self, prof, system, user, schema):
        import anthropic   # optional dependency: pip install ".[live]"

        if self._client is None:
            from mqc.secrets import get_secret
            key = get_secret(self.settings, "ANTHROPIC_API_KEY")
            self._client = anthropic.Anthropic(api_key=key) if key else anthropic.Anthropic()
        kwargs = dict(model=prof.model, max_tokens=16000, system=system,
                      messages=[{"role": "user", "content": user}],
                      output_config={"effort": prof.effort or "medium",
                                     "format": {"type": "json_schema", "schema": schema}})
        if prof.fallbacks == "default":
            resp = self._client.beta.messages.create(**kwargs, betas=["server-side-fallback-2026-07-01"],
                                                     fallbacks="default")
        else:
            resp = self._client.messages.create(**kwargs)
        if resp.stop_reason != "end_turn":   # max_tokens, refusal, schema_enforcement_failed ...
            raise RuntimeError(f"model gave no usable output: {resp.stop_reason}")
        text = next(b.text for b in reversed(resp.content) if b.type == "text")
        return json.loads(text), resp.usage.input_tokens, resp.usage.output_tokens

    def _openai(self, prof, system, user, schema, step):
        if not prof.model:
            raise RuntimeError("No OpenAI model name set: put OPENAI_MODEL=... in your .env")
        if self._oa is None:
            from openai import OpenAI   # optional dependency: pip install ".[openai]"
            from mqc.secrets import get_secret
            key = get_secret(self.settings, "OPENAI_API_KEY")
            self._oa = OpenAI(api_key=key) if key else OpenAI()
        resp = self._oa.chat.completions.create(
            model=prof.model,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            response_format={"type": "json_schema",
                             "json_schema": {"name": step, "schema": schema, "strict": True}},
        )
        choice = resp.choices[0]
        if choice.finish_reason != "stop" or not choice.message.content:
            raise RuntimeError(f"model gave no usable output: {choice.finish_reason}")
        return json.loads(choice.message.content), resp.usage.prompt_tokens, resp.usage.completion_tokens
