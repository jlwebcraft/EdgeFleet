"""Validated runtime configuration loading for EdgeFleet."""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, field_validator

EnvironmentName = Literal["development", "test", "staging", "production"]
LogLevelName = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]

_ENV_KEY_MAP: dict[str, str] = {
    "EDGEFLEET_ENV": "env",
    "EDGEFLEET_LOG_LEVEL": "log_level",
}


class ConfigurationError(ValueError):
    """Raised when configuration syntax or validation fails."""


class EdgeFleetSettings(BaseModel):
    """Validated, immutable EdgeFleet application settings."""

    model_config = ConfigDict(
        frozen=True,
        extra="forbid",
        hide_input_in_errors=True,
    )

    env: EnvironmentName = "development"
    log_level: LogLevelName = "INFO"

    @field_validator("env", mode="before")
    @classmethod
    def _normalize_env(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip().lower()
        return value

    @field_validator("log_level", mode="before")
    @classmethod
    def _normalize_log_level(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip().upper()
        return value


def _parse_env_file(env_file: Path) -> dict[str, str]:
    """Parse simple KEY=VALUE entries from a local .env file without shell execution."""
    parsed: dict[str, str] = {}
    content = env_file.read_text(encoding="utf-8")
    for line_number, raw_line in enumerate(content.splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            msg = f"Malformed line {line_number} in {env_file.name}: expected KEY=VALUE."
            raise ConfigurationError(msg)
        key, raw_value = line.split("=", maxsplit=1)
        clean_key = key.strip()
        if not clean_key:
            msg = f"Empty key on line {line_number} in {env_file.name}."
            raise ConfigurationError(msg)
        value = raw_value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
            value = value[1:-1]
        parsed[clean_key] = value
    return parsed


def load_settings(
    *,
    environ: Mapping[str, str] | None = None,
    env_file: Path | None = Path(".env"),
) -> EdgeFleetSettings:
    """Load and validate EdgeFleet settings from process env and an optional .env file.

    Explicit process environment variables take precedence over values in ``env_file``.
    """
    source_env: Mapping[str, str] = os.environ if environ is None else environ
    merged: dict[str, str] = {}

    if env_file is not None and env_file.is_file():
        merged.update(_parse_env_file(env_file))

    for env_key in _ENV_KEY_MAP:
        if env_key in source_env:
            merged[env_key] = source_env[env_key]

    init_values: dict[str, str] = {
        field_name: merged[env_key]
        for env_key, field_name in _ENV_KEY_MAP.items()
        if env_key in merged
    }

    return EdgeFleetSettings.model_validate(init_values)
