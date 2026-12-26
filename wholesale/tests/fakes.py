"""Test doubles for the LLM layer. FakeLLM implements the same interface as ChatModelClient."""

from __future__ import annotations

import json
from pathlib import Path

from creditlens.agents.schemas import CitedValue, ExtractOut

SYNTHETIC = Path(__file__).resolve().parents[1] / "data" / "synthetic"


class FakeLLM:
    provider = "fake"
    model_id = "fake-model"

    def __init__(self, answers: dict):
        """answers: schema class -> object to return, or a callable taking the user prompt."""
        self.answers = answers
        self.calls: list[tuple[str, str]] = []

    def structured(self, schema, system: str, user: str):
        self.calls.append((schema.__name__, user))
        answer = self.answers[schema]
        return answer(user) if callable(answer) else answer

    def text(self, system: str, user: str) -> str:
        self.calls.append(("text", user))
        return self.answers[str]


def ground_truth_extract(case_id: str, mutate=None) -> ExtractOut:
    """An ExtractOut that repeats the case.json ground truth exactly. mutate(field_dict) can alter it."""
    truth = json.loads((SYNTHETIC / case_id / "case.json").read_text(encoding="utf-8"))
    fields = {}
    for name in ExtractOut.model_fields:
        fact = truth["facts"].get(name)
        if fact is None:
            fields[name] = CitedValue()
        else:
            fields[name] = CitedValue(value=fact["value"], doc=fact["doc"], page=fact["page"], quote=fact["quote"])
    if mutate:
        mutate(fields)
    return ExtractOut(**fields)


def load_pages(case_id: str) -> dict[str, list[str]]:
    """Page text for a case, exactly as the loader reads it."""
    from creditlens.docs.loader import load_case

    records = load_case(SYNTHETIC / case_id)
    return {doc: rec.pages for doc, rec in records.items() if rec.status == "LOADED"}
