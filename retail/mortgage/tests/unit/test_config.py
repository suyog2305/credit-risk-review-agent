import pytest
import yaml

from mqc.config import ConfigError, load_bank_models, load_settings


def test_loads_local_settings(settings):
    assert settings.environment == "local"
    assert settings.model_mode == "mock"
    assert load_bank_models(settings).steps["extract_income"] == "fast"


def test_missing_setting_stops_with_clear_message(settings_file):
    data = yaml.safe_load(settings_file.read_text())
    del data["storage"]["loan_tape"]
    settings_file.write_text(yaml.safe_dump(data))
    with pytest.raises(ConfigError, match="loan_tape"):
        load_settings(settings_file)


def test_misspelt_setting_is_caught(settings_file):
    data = yaml.safe_load(settings_file.read_text())
    data["model_mood"] = "mock"
    settings_file.write_text(yaml.safe_dump(data))
    with pytest.raises(ConfigError, match="model_mood"):
        load_settings(settings_file)
