"""Typed domain identifiers, JSON-safe frozen mappings, and shared validation helpers."""

from __future__ import annotations

import math
from collections.abc import Iterator, Mapping, Sequence
from enum import Enum, auto
from types import MappingProxyType
from typing import TYPE_CHECKING, Annotated, Final, TypeAlias

from pydantic import (
    BeforeValidator,
    ConfigDict,
    Field,
    GetCoreSchemaHandler,
    GetJsonSchemaHandler,
    RootModel,
    field_validator,
)
from pydantic.json_schema import JsonSchemaValue
from pydantic_core import CoreSchema, core_schema

JsonScalar: TypeAlias = str | int | float | bool | None
JsonValue: TypeAlias = JsonScalar | tuple["JsonValue", ...] | Mapping[str, "JsonValue"]


def normalize_identifier_str(value: object) -> str:
    """Validate and normalize a non-empty, whitespace-free identifier string."""
    if not isinstance(value, str):
        msg = "Identifier must be a string."
        raise ValueError(msg)
    normalized = value.strip()
    if not normalized:
        msg = "Identifier must not be empty or blank."
        raise ValueError(msg)
    if any(ch.isspace() or not ch.isprintable() for ch in normalized):
        msg = "Identifier must contain only printable, non-whitespace characters."
        raise ValueError(msg)
    return normalized


def normalize_optional_label(value: object) -> str | None:
    """Validate an optional human-readable label (None or non-empty stripped string)."""
    if value is None:
        return None
    if not isinstance(value, str):
        msg = "Label must be a string or None."
        raise ValueError(msg)
    stripped = value.strip()
    if not stripped:
        msg = "Label must not be blank when provided."
        raise ValueError(msg)
    return stripped


def validate_finite_float(value: object) -> float:
    """Validate a finite numeric scalar (rejecting booleans, NaN, and infinity)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        msg = "Value must be a finite int or float."
        raise ValueError(msg)
    numeric = float(value)
    if not math.isfinite(numeric):
        msg = "Numeric value must be finite (NaN and Inf are rejected)."
        raise ValueError(msg)
    return numeric


def _freeze_json_value(value: object) -> JsonValue:
    """Recursively validate and convert JSON-compatible structures to immutable equivalents."""
    if value is None or isinstance(value, (bool, str, int)):
        return value
    if isinstance(value, float):
        return validate_finite_float(value)
    if isinstance(value, DomainIdentifier):
        return value.root
    if isinstance(value, (list, tuple)):
        return tuple(_freeze_json_value(item) for item in value)
    if isinstance(value, Mapping):
        return FrozenJsonMap(value)
    msg = f"Unsupported JSON payload value type: {type(value).__name__}."
    raise ValueError(msg)


def _thaw_json_value(value: JsonValue) -> object:
    """Convert frozen mapping/tuple structures back to plain dicts/lists for JSON export."""
    if isinstance(value, Mapping):
        return {key: _thaw_json_value(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_thaw_json_value(item) for item in value]
    return value


class FrozenJsonMap(Mapping[str, JsonValue]):
    """Deeply immutable, JSON-serializable string-keyed mapping."""

    __slots__ = ("_data",)

    def __init__(self, raw: object = None) -> None:
        if raw is None:
            self._data: Mapping[str, JsonValue] = MappingProxyType({})
            return
        if not isinstance(raw, Mapping):
            msg = "Structured payload/data must be a mapping."
            raise ValueError(msg)
        frozen: dict[str, JsonValue] = {}
        for key, item in raw.items():
            if not isinstance(key, str):
                msg = "Mapping keys in JSON payloads must be strings."
                raise ValueError(msg)
            frozen[key] = _freeze_json_value(item)
        self._data = MappingProxyType(frozen)

    def __getitem__(self, key: str) -> JsonValue:
        return self._data[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self._data)

    def __len__(self) -> int:
        return len(self._data)

    def __repr__(self) -> str:
        return f"FrozenJsonMap({dict(self._data)!r})"

    def to_dict(self) -> dict[str, object]:
        """Return a mutable plain-dict copy for JSON export."""
        return {key: _thaw_json_value(item) for key, item in self._data.items()}

    @classmethod
    def validate(cls, value: object) -> FrozenJsonMap:
        """Validate and freeze an arbitrary mapping input."""
        if isinstance(value, FrozenJsonMap):
            return value
        if not isinstance(value, Mapping):
            msg = "Structured payload/data must be a mapping."
            raise ValueError(msg)
        return cls(value)

    @classmethod
    def __get_pydantic_core_schema__(
        cls,
        _source_type: object,
        _handler: GetCoreSchemaHandler,
    ) -> CoreSchema:
        return core_schema.no_info_plain_validator_function(
            cls.validate,
            serialization=core_schema.plain_serializer_function_ser_schema(
                lambda m: m.to_dict() if isinstance(m, FrozenJsonMap) else m
            ),
        )

    @classmethod
    def __get_pydantic_json_schema__(
        cls,
        _core_schema: CoreSchema,
        _handler: GetJsonSchemaHandler,
    ) -> JsonSchemaValue:
        return {"type": "object"}


FiniteFloat: TypeAlias = Annotated[float, BeforeValidator(validate_finite_float)]
PositiveFiniteFloat: TypeAlias = Annotated[
    float, BeforeValidator(validate_finite_float), Field(gt=0.0)
]


class DomainIdentifier(RootModel[str]):
    """Base nominal identifier type with strict validation and deterministic ordering."""

    model_config = ConfigDict(frozen=True)

    @field_validator("root", mode="before")
    @classmethod
    def _validate_root(cls, value: object) -> str:
        if isinstance(value, DomainIdentifier):
            if type(value) is cls:
                return value.root
            msg = f"Expected {cls.__name__}, got {type(value).__name__}."
            raise ValueError(msg)
        return normalize_identifier_str(value)

    def __str__(self) -> str:
        return self.root

    def __lt__(self, other: object) -> bool:
        if type(other) is not type(self):
            return NotImplemented
        return self.root < other.root

    def __le__(self, other: object) -> bool:
        if type(other) is not type(self):
            return NotImplemented
        return self.root <= other.root

    def __gt__(self, other: object) -> bool:
        if type(other) is not type(self):
            return NotImplemented
        return self.root > other.root

    def __ge__(self, other: object) -> bool:
        if type(other) is not type(self):
            return NotImplemented
        return self.root >= other.root


class RobotId(DomainIdentifier):
    """Unique identifier for a robot agent."""


class TaskId(DomainIdentifier):
    """Unique identifier for a warehouse pickup-and-delivery task."""


class MapId(DomainIdentifier):
    """Unique identifier for a warehouse map."""


class StationId(DomainIdentifier):
    """Unique identifier for a pickup or drop-off station."""


class ObstacleId(DomainIdentifier):
    """Unique identifier for a static or dynamic warehouse obstacle."""


class MessageId(DomainIdentifier):
    """Unique identifier for a P2P coordination message."""


class EventId(DomainIdentifier):
    """Unique identifier for a simulation event."""


class ReservationId(DomainIdentifier):
    """Unique identifier for a spatial-temporal cell or edge reservation."""


class ConfigurationId(DomainIdentifier):
    """Unique identifier for a static fleet membership configuration (ADR-014 compatible)."""


class _UnsetType(Enum):
    """Sentinel type distinguishing omitted update parameters from explicit None."""

    UNSET = auto()


_UNSET: Final = _UnsetType.UNSET


class ClaimId(DomainIdentifier):
    """Unique identifier for a task ownership claim attempt (ADR-014 compatible)."""


class ScenarioId(DomainIdentifier):
    """Unique identifier for a reproducible warehouse scenario configuration."""


JsonInputValue: TypeAlias = (
    JsonScalar | DomainIdentifier | Sequence["JsonInputValue"] | Mapping[str, "JsonInputValue"]
)

if TYPE_CHECKING:
    FrozenJsonField: TypeAlias = Mapping[str, JsonInputValue]
else:
    FrozenJsonField = FrozenJsonMap
