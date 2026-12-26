"""Loads and checks the settings file. Stops with a clear message if anything is missing."""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, ValidationError, model_validator

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SETTINGS = REPO_ROOT / "config" / "settings.local.yaml"
_ENV = re.compile(r"\$\{([A-Z0-9_]+)\}")


class ConfigError(RuntimeError):
    pass


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Storage(_Strict):
    adapter: Literal["local_folder", "gold_local", "azure_blob", "sharepoint"]
    # local_folder: reads the raw dummy tape and document folders (phase 1)
    loan_tape: str | None = None
    documents_root: str | None = None
    sample_file: str | None = None
    # gold_local: reads the gold layer the pipeline builds on disk (phase 3)
    gold_root: str | None = None
    # azure_blob: reads the same gold layer from an Azure storage container (phase 2+)
    account_url: str | None = None
    container: str | None = None

    @model_validator(mode="after")
    def _needs(self):
        need = {"local_folder": ["loan_tape", "documents_root", "sample_file"],
                "gold_local": ["gold_root"], "azure_blob": ["account_url", "container"],
                "sharepoint": []}[self.adapter]
        missing = [f for f in need if not getattr(self, f)]
        if missing:
            raise ValueError(f"adapter '{self.adapter}' needs: {', '.join(missing)}")
        return self


class Secrets(_Strict):
    source: Literal["env", "key_vault"]
    key_vault_url: str = ""


class Audit(_Strict):
    sink: Literal["jsonl", "app_insights"]
    path: str


class Tools(_Strict):
    transport: Literal["mcp_stdio", "mcp_http", "in_process"]
    url: str | None = None     # mcp_http only, e.g. https://<app>.internal.<env>/mcp


class AgentSettings(_Strict):
    prompt_version: str
    allowed_tools: list[str]
    allowed_fields: list[str]


class Rules(_Strict):
    income_variance_tolerance_pct: float


class Population(_Strict):
    adapter: str                  # registered population source, e.g. excel_tape
    path: str | None = None


class EngineSettings(_Strict):
    pack_dir: str                 # the QC pack: tests, policy, sampling, audit types
    store_path: str               # findings store (SQLite locally; Azure SQL later)
    population: Population


class Settings(_Strict):
    environment: Literal["local", "azure"]
    bank_profile: str
    model_mode: Literal["mock", "live"]
    storage: Storage
    secrets: Secrets
    audit: Audit
    tools: Tools
    agents: dict[str, AgentSettings]
    rules: Rules
    engine: EngineSettings | None = None

    def path(self, rel: str) -> Path:
        p = Path(rel)
        return p if p.is_absolute() else REPO_ROOT / p


class Profile(_Strict):
    provider: Literal["mock", "anthropic", "openai", "azure_openai", "foundry"]
    model: str
    effort: str | None = None
    fallbacks: Literal["none", "default"] = "none"
    price_usd_per_mtok: dict[str, float]


class BankModels(_Strict):
    bank: str
    profiles: dict[str, Profile]
    steps: dict[str, str]


def _expand(obj):
    if isinstance(obj, str):
        return _ENV.sub(lambda m: os.environ.get(m.group(1), ""), obj)
    if isinstance(obj, dict):
        return {k: _expand(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_expand(v) for v in obj]
    return obj


def _load_yaml(path: Path) -> dict:
    if not path.exists():
        raise ConfigError(f"Settings file not found: {path}")
    return _expand(yaml.safe_load(path.read_text()) or {})


def load_dotenv(path: Path = REPO_ROOT / ".env") -> None:  # also reads .env.azure (written by demo-up)
    """Reads KEY=VALUE lines from the local .env into the environment (never overrides,
    never logs). Keys stay on your machine; the repo only has .env.example."""
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            if v.strip():
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def load_settings(path: str | Path | None = None) -> Settings:
    load_dotenv()
    load_dotenv(REPO_ROOT / ".env.azure")
    path = Path(path or os.environ.get("MQC_SETTINGS") or DEFAULT_SETTINGS)
    try:
        return Settings(**_load_yaml(path))
    except ValidationError as e:
        problems = "; ".join(f"{'.'.join(map(str, err['loc']))}: {err['msg']}" for err in e.errors())
        raise ConfigError(f"Settings file {path.name} has problems: {problems}") from None


def load_bank_models(settings: Settings) -> BankModels:
    path = settings.path(settings.bank_profile)
    try:
        models = BankModels(**_load_yaml(path))
    except ValidationError as e:
        problems = "; ".join(f"{'.'.join(map(str, err['loc']))}: {err['msg']}" for err in e.errors())
        raise ConfigError(f"Bank profile {path.name} has problems: {problems}") from None
    for step, prof in models.steps.items():
        if prof not in models.profiles:
            raise ConfigError(f"Step '{step}' points at unknown profile '{prof}'")
    return models
