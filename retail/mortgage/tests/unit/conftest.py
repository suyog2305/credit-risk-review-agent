import json
from pathlib import Path

import pytest
import yaml

from mqc.config import DEFAULT_SETTINGS, load_settings


@pytest.fixture
def settings_file(tmp_path) -> Path:
    data = yaml.safe_load(DEFAULT_SETTINGS.read_text())
    data["audit"]["path"] = str(tmp_path / "audit.jsonl")
    p = tmp_path / "settings.yaml"
    p.write_text(yaml.safe_dump(data))
    return p


@pytest.fixture
def settings(settings_file):
    return load_settings(settings_file)


@pytest.fixture
def audit_lines(settings):
    def read():
        path = settings.path(settings.audit.path)
        return [json.loads(l) for l in path.read_text().splitlines()] if path.exists() else []
    return read
