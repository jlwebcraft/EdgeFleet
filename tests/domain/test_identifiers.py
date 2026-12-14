"""Unit tests for typed domain identifiers and frozen JSON helpers."""

from __future__ import annotations

import math

import pytest
from pydantic import BaseModel, ValidationError

from edgefleet.domain.identifiers import (
    ClaimId,
    ConfigurationId,
    EventId,
    FrozenJsonField,
    FrozenJsonMap,
    MapId,
    MessageId,
    ObstacleId,
    PositiveFiniteFloat,
    ReservationId,
    RobotId,
    StationId,
    TaskId,
)


class _MappingHolder(BaseModel):
    payload: FrozenJsonField


class _PositiveFloatHolder(BaseModel):
    value: PositiveFiniteFloat


def test_valid_identifiers_and_normalization() -> None:
    robot = RobotId("  robot-01  ")
    assert robot.root == "robot-01"
    assert str(robot) == "robot-01"
    assert TaskId("task_1") == TaskId("task_1")
    assert MapId("map-a").root == "map-a"
    assert StationId("pickup:1").root == "pickup:1"
    assert ObstacleId("obs-9").root == "obs-9"
    assert MessageId("msg-1").root == "msg-1"
    assert EventId("evt-1").root == "evt-1"
    assert ReservationId("res-1").root == "res-1"


@pytest.mark.parametrize("bad_value", ["", "   ", "\t\n", "robot 1", "robot\tid", "bad\x00id"])
def test_empty_or_malformed_identifiers_rejected(bad_value: str) -> None:
    with pytest.raises(ValidationError):
        RobotId(bad_value)


@pytest.mark.parametrize("bad_type", [123, None, True, 1.5])
def test_non_string_identifiers_rejected(bad_type: object) -> None:
    with pytest.raises(ValidationError):
        RobotId(bad_type)  # type: ignore[arg-type]


def test_distinct_identifier_types_equality_hashing_and_ordering() -> None:
    r1 = RobotId("robot-01")
    r2 = RobotId("robot-02")
    t1 = TaskId("robot-01")

    assert r1 != t1
    assert hash(r1) == hash(RobotId("robot-01"))
    assert sorted([r2, r1]) == [r1, r2]

    with pytest.raises(TypeError):
        _ = r1 < t1

    with pytest.raises(ValidationError):
        RobotId(t1)  # type: ignore[arg-type]


def test_frozen_json_map_immutability_and_finite_validation() -> None:
    holder = _MappingHolder.model_validate(
        {"payload": {"robot": RobotId("r1"), "nested": {"ticks": [1, 2]}}}
    )
    assert isinstance(holder.payload, FrozenJsonMap)
    assert holder.payload["robot"] == "r1"

    nested = holder.payload["nested"]
    assert isinstance(nested, FrozenJsonMap)
    assert nested["ticks"] == (1, 2)

    with pytest.raises(TypeError):
        holder.payload["extra"] = 1  # type: ignore[index]

    round_trip = _MappingHolder.model_validate_json(holder.model_dump_json())
    assert round_trip == holder

    with pytest.raises(ValidationError):
        _MappingHolder(payload={"nan_val": math.nan})

    with pytest.raises(ValidationError):
        _MappingHolder(payload={"inf_val": math.inf})

    # Non-string mapping keys, arbitrary objects, and non-positive PositiveFiniteFloat rejected.
    with pytest.raises(ValidationError):
        _MappingHolder.model_validate({"payload": {1: "bad"}})

    with pytest.raises(ValidationError):
        _MappingHolder.model_validate({"payload": {"obj": object()}})

    assert isinstance(holder.payload.to_dict(), dict)
    assert ClaimId("c1") != ConfigurationId("c1")
    with pytest.raises(ValidationError):
        _PositiveFloatHolder(value=0.0)
    with pytest.raises(ValidationError):
        _PositiveFloatHolder(value=-1.0)
    with pytest.raises(ValidationError):
        _PositiveFloatHolder.model_validate({"value": True})
