"""Unit tests for safe EdgeFleet configuration loading and validation."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from edgefleet.config import ConfigurationError, EdgeFleetSettings, load_settings


def test_default_settings_with_isolated_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("EDGEFLEET_ENV", raising=False)
    monkeypatch.delenv("EDGEFLEET_LOG_LEVEL", raising=False)

    settings = load_settings(env_file=None)

    assert settings.env == "development"
    assert settings.log_level == "INFO"


def test_environment_variable_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EDGEFLEET_ENV", " production ")
    monkeypatch.setenv("EDGEFLEET_LOG_LEVEL", "debug")

    settings = load_settings(env_file=None)

    assert settings.env == "production"
    assert settings.log_level == "DEBUG"


@pytest.mark.parametrize("env_value", ["development", "test", "staging", "production"])
@pytest.mark.parametrize("log_level", ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"])
def test_supported_configuration_values(
    monkeypatch: pytest.MonkeyPatch,
    env_value: str,
    log_level: str,
) -> None:
    monkeypatch.setenv("EDGEFLEET_ENV", env_value)
    monkeypatch.setenv("EDGEFLEET_LOG_LEVEL", log_level)

    settings = load_settings(env_file=None)

    assert settings.env == env_value
    assert settings.log_level == log_level


def test_env_file_loaded_and_overridden_by_process_env(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    dotenv = tmp_path / ".env"
    dotenv.write_text(
        "# Local override\nEDGEFLEET_ENV=staging\nEDGEFLEET_LOG_LEVEL='warning'\n",
        encoding="utf-8",
    )
    monkeypatch.delenv("EDGEFLEET_ENV", raising=False)
    monkeypatch.setenv("EDGEFLEET_LOG_LEVEL", "ERROR")

    settings = load_settings(env_file=dotenv)

    assert settings.env == "staging"
    assert settings.log_level == "ERROR"


def test_invalid_env_rejected_without_leaking_input(monkeypatch: pytest.MonkeyPatch) -> None:
    sentinel = "sensitive-invalid-env-value"
    monkeypatch.setenv("EDGEFLEET_ENV", sentinel)
    monkeypatch.delenv("EDGEFLEET_LOG_LEVEL", raising=False)

    with pytest.raises(ValidationError) as exc_info:
        load_settings(env_file=None)

    assert sentinel not in str(exc_info.value)


def test_invalid_log_level_rejected_without_leaking_input(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sentinel = "sensitive-invalid-log-level"
    monkeypatch.delenv("EDGEFLEET_ENV", raising=False)
    monkeypatch.setenv("EDGEFLEET_LOG_LEVEL", sentinel)

    with pytest.raises(ValidationError) as exc_info:
        load_settings(env_file=None)

    assert sentinel not in str(exc_info.value)


def test_malformed_env_file_rejected_without_leaking_content(tmp_path: Path) -> None:
    dotenv = tmp_path / ".env"
    sentinel = "SECRET_TOKEN_WITHOUT_EQUALS"
    dotenv.write_text(f"{sentinel}\n", encoding="utf-8")

    with pytest.raises(ConfigurationError) as exc_info:
        load_settings(environ={}, env_file=dotenv)

    assert "Malformed line 1" in str(exc_info.value)
    assert sentinel not in str(exc_info.value)


def test_settings_are_immutable_and_reject_unknown_fields() -> None:
    settings = EdgeFleetSettings()

    with pytest.raises(ValidationError):
        settings.env = "production"

    with pytest.raises(ValidationError):
        EdgeFleetSettings.model_validate({"unknown_option": "x"})
