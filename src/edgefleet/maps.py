"""Versioned JSON warehouse-map loading and domain validation helpers (Roadmap 2.3)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Final

from pydantic import ValidationError

from edgefleet.domain.warehouse import WarehouseMap

SUPPORTED_MAP_SCHEMA_VERSION: Final[int] = 1

_REQUIRED_TOP_LEVEL_FIELDS: Final[tuple[str, ...]] = (
    "schema_version",
    "map_id",
    "width",
    "height",
    "cells",
    "static_obstacles",
    "pickup_stations",
    "drop_off_stations",
)


class MapLoadError(Exception):
    """Base error raised when a warehouse map cannot be read, parsed, or validated."""


class MapFileError(MapLoadError):
    """Raised when a map file cannot be opened or decoded as UTF-8."""


class MapParseError(MapLoadError):
    """Raised when raw map content is not valid, strict UTF-8 JSON."""


class MapSchemaError(MapLoadError):
    """Raised when map document schema version or top-level structure is unsupported."""


class MapValidationError(MapLoadError):
    """Raised when parsed map data violates ``WarehouseMap`` domain invariants."""


def _reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """Reject duplicate JSON object keys rather than silently overwriting earlier values."""
    obj: dict[str, object] = {}
    for key, value in pairs:
        if key in obj:
            msg = f"Duplicate JSON object key {key!r} is not allowed in map documents."
            raise ValueError(msg)
        obj[key] = value
    return obj


def _reject_non_finite_constant(token: str) -> object:
    """Reject non-standard JSON numeric constants such as NaN and Infinity."""
    msg = f"Non-finite JSON constant {token!r} is not allowed in map documents."
    raise ValueError(msg)


def _format_validation_error(exc: ValidationError) -> str:
    """Format Pydantic error locations and messages into a concise summary."""
    parts: list[str] = []
    for err in exc.errors():
        loc = ".".join(str(segment) for segment in err.get("loc", ())) or "<root>"
        parts.append(f"{loc}: {err.get('msg', 'validation error')}")
    return "; ".join(parts)


def load_map_from_json(raw_json: str) -> WarehouseMap:
    """Parse strict UTF-8 JSON text and validate it into a ``WarehouseMap``.

    Uses ``WarehouseMap.model_validate`` as the single source of truth for domain
    invariants after checking strict JSON syntax, schema version, and required
    top-level document fields.
    """
    try:
        parsed: object = json.loads(
            raw_json,
            object_pairs_hook=_reject_duplicate_keys,
            parse_constant=_reject_non_finite_constant,
        )
    except (json.JSONDecodeError, TypeError, ValueError) as exc:
        msg = f"Malformed warehouse map JSON: {exc}"
        raise MapParseError(msg) from exc

    if not isinstance(parsed, dict):
        msg = f"Warehouse map root must be a JSON object, got {type(parsed).__name__}."
        raise MapParseError(msg)

    missing_fields = [field for field in _REQUIRED_TOP_LEVEL_FIELDS if field not in parsed]
    if missing_fields:
        msg = f"Missing required map document field(s): {', '.join(missing_fields)}."
        raise MapSchemaError(msg)

    schema_version = parsed["schema_version"]
    if isinstance(schema_version, bool) or not isinstance(schema_version, int):
        msg = f"Map 'schema_version' must be an integer (got {type(schema_version).__name__})."
        raise MapSchemaError(msg)
    if schema_version != SUPPORTED_MAP_SCHEMA_VERSION:
        msg = (
            f"Unsupported map schema_version {schema_version}; "
            f"supported version is {SUPPORTED_MAP_SCHEMA_VERSION}."
        )
        raise MapSchemaError(msg)

    map_payload = {key: value for key, value in parsed.items() if key != "schema_version"}
    try:
        return WarehouseMap.model_validate(map_payload)
    except ValidationError as exc:
        msg = f"Warehouse map validation failed: {_format_validation_error(exc)}"
        raise MapValidationError(msg) from exc


def load_map_from_file(path: str | os.PathLike[str]) -> WarehouseMap:
    """Read UTF-8 JSON from ``path`` and return a validated ``WarehouseMap``."""
    map_path = Path(path)
    if not map_path.exists():
        msg = f"Warehouse map file not found: {map_path}"
        raise MapFileError(msg)
    if not map_path.is_file():
        msg = f"Warehouse map path is not a regular file: {map_path}"
        raise MapFileError(msg)

    try:
        raw_text = map_path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        msg = f"Warehouse map file is not valid UTF-8 ({map_path}): {exc}"
        raise MapFileError(msg) from exc
    except OSError as exc:
        msg = f"Failed to read warehouse map file ({map_path}): {exc}"
        raise MapFileError(msg) from exc

    return load_map_from_json(raw_text)
