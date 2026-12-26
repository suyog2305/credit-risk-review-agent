"""Secrets come from the environment on a laptop (.env) and from Azure Key Vault in Azure.
The code asks for a secret by name; the settings file says where to look. Values are never logged."""
from __future__ import annotations

import os

_cache: dict[str, str | None] = {}


def get_secret(settings, name: str) -> str | None:
    if settings.secrets.source == "env":
        return os.environ.get(name)
    if name not in _cache:
        from azure.identity import DefaultAzureCredential        # pip install ".[azure]"
        from azure.keyvault.secrets import SecretClient
        from azure.core.exceptions import ResourceNotFoundError
        client = SecretClient(settings.secrets.key_vault_url, DefaultAzureCredential())
        try:   # Key Vault names can't hold underscores: ANTHROPIC_API_KEY -> anthropic-api-key
            _cache[name] = client.get_secret(name.lower().replace("_", "-")).value
        except ResourceNotFoundError:
            _cache[name] = None
    return _cache[name]
