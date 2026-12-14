"""Unit tests for RobotDefinition and RobotState domain models."""

from __future__ import annotations

import math

import pytest
from pydantic import ValidationError

from edgefleet.domain.geometry import GridCoord
from edgefleet.domain.identifiers import RobotId, TaskId
from edgefleet.domain.navigation import Path
from edgefleet.domain.robot import (
    FootprintModel,
    RobotAvailability,
    RobotDefinition,
    RobotHealthStatus,
    RobotState,
    SingleCellFootprint,
)


def test_valid_robot_definition_and_state_snapshot_copy() -> None:
    robot_def = RobotDefinition(
        robot_id=RobotId("robot-01"),
        initial_position=GridCoord(x=0, y=1),
        battery_capacity=100.0,
        initial_battery=90.0,
        low_battery_threshold=15.0,
    )
    assert robot_def.initial_battery == 90.0

    state = RobotState(
        robot_id=robot_def.robot_id,
        position=robot_def.initial_position,
        battery_level=robot_def.initial_battery,
        battery_capacity=robot_def.battery_capacity,
        health=RobotHealthStatus.HEALTHY,
        availability=RobotAvailability.IDLE,
        state_version=0,
        updated_at_tick=0,
    )
    next_state = state.with_updates(
        position=GridCoord(x=1, y=1),
        availability=RobotAvailability.NAVIGATING,
        current_task_id=TaskId("task-01"),
        state_version=1,
        updated_at_tick=1,
    )
    assert next_state is not state
    assert state.position == GridCoord(x=0, y=1)
    assert state.availability is RobotAvailability.IDLE
    assert state.current_task_id is None
    assert next_state.position == GridCoord(x=1, y=1)
    assert next_state.battery_level == 90.0
    assert RobotState.model_validate_json(next_state.model_dump_json()) == next_state


@pytest.mark.parametrize("availability", list(RobotAvailability))
def test_all_supported_availability_states_valid(availability: RobotAvailability) -> None:
    task_ref = None if availability is RobotAvailability.IDLE else TaskId("task-1")
    state = RobotState(
        robot_id=RobotId("r1"),
        position=GridCoord(x=0, y=0),
        battery_level=50.0,
        availability=availability,
        current_task_id=task_ref,
    )
    assert state.availability is availability


def test_invalid_robot_battery_states_and_coordinates_rejected() -> None:
    with pytest.raises(ValidationError):
        RobotDefinition(
            robot_id=RobotId("r1"),
            initial_position=GridCoord(x=0, y=0),
            battery_capacity=100.0,
            initial_battery=110.0,
        )

    with pytest.raises(ValidationError):
        RobotDefinition(
            robot_id=RobotId("r1"),
            initial_position=GridCoord(x=0, y=0),
            battery_capacity=0.0,
            initial_battery=0.0,
        )

    with pytest.raises(ValidationError):
        RobotState(
            robot_id=RobotId("r1"),
            position=GridCoord(x=0, y=0),
            battery_level=-1.0,
        )

    with pytest.raises(ValidationError):
        RobotState(
            robot_id=RobotId("r1"),
            position=GridCoord(x=0, y=0),
            battery_level=math.nan,
        )

    with pytest.raises(ValidationError):
        RobotState.model_validate(
            {
                "robot_id": "r1",
                "position": {"x": 0, "y": 0},
                "battery_level": 80.0,
                "availability": "teleporting",
            }
        )

    with pytest.raises(ValidationError):
        RobotState(
            robot_id=RobotId("r1"),
            position=GridCoord(x=0, y=0),
            battery_level=80.0,
            availability=RobotAvailability.IDLE,
            current_task_id=TaskId("t1"),
        )

    with pytest.raises(ValidationError):
        RobotDefinition(
            robot_id=RobotId("r1"),
            initial_position=GridCoord(x=0, y=0),
            battery_capacity=50.0,
            initial_battery=40.0,
            low_battery_threshold=60.0,
        )

    with pytest.raises(ValidationError):
        RobotState.model_validate(
            {
                "robot_id": "r1",
                "position": {"x": 0, "y": 0},
                "battery_level": True,
                "state_version": 0,
            }
        )

    with pytest.raises(ValidationError):
        RobotState(
            robot_id=RobotId("r1"),
            position=GridCoord(x=0, y=0),
            battery_level=80.0,
            state_version=-1,
        )


def test_validated_robot_state_replacement_rejects_invalid_updates() -> None:
    state = RobotState(
        robot_id=RobotId("robot-01"),
        position=GridCoord(x=1, y=2),
        battery_level=80.0,
        battery_capacity=100.0,
        availability=RobotAvailability.ASSIGNED,
        current_task_id=TaskId("task-01"),
        state_version=1,
        updated_at_tick=3,
    )

    # Valid explicit clearing to IDLE succeeds and preserves unchanged fields.
    cleared = state.with_updates(
        availability=RobotAvailability.IDLE,
        current_task_id=None,
        state_version=2,
        updated_at_tick=4,
    )
    assert cleared.robot_id == state.robot_id
    assert cleared.position == state.position
    assert cleared.battery_level == 80.0
    assert state.availability is RobotAvailability.ASSIGNED
    assert state.current_task_id == TaskId("task-01")

    with pytest.raises(ValidationError):
        state.with_updates(battery_level=-5.0)

    with pytest.raises(ValidationError):
        state.with_updates(battery_level=120.0)

    with pytest.raises(ValidationError):
        state.with_updates(availability="bogus")  # type: ignore[arg-type]

    # Cross-field invariant: transitioning to IDLE without clearing current_task_id fails.
    with pytest.raises(ValidationError):
        state.with_updates(availability=RobotAvailability.IDLE)

    # Unknown keys rejected when reconstructing from model_dump() + updates.
    with pytest.raises(ValidationError):
        RobotState.model_validate({**state.model_dump(), "unknown_field": 1})

    with pytest.raises(TypeError):
        state.with_updates(unknown_field=1)  # type: ignore[call-arg]


def test_single_cell_footprint_contract() -> None:
    footprint = SingleCellFootprint()
    assert isinstance(footprint, FootprintModel)
    assert footprint.cell_count == 1

    p1 = GridCoord(x=0, y=0)
    p2 = GridCoord(x=3, y=4)
    assert footprint.occupied_cells(p1) == frozenset({p1})
    assert footprint.occupied_cells(p2) == frozenset({p2})

    robot_def = RobotDefinition(robot_id=RobotId("r1"), initial_position=p1)
    assert robot_def.footprint == footprint
    assert robot_def.footprint.occupied_cells(p1) == frozenset({p1})

    state = RobotState(
        robot_id=robot_def.robot_id,
        position=p2,
        battery_level=robot_def.initial_battery,
        battery_capacity=robot_def.battery_capacity,
        footprint=robot_def.footprint,
    )
    assert state.current_path == Path()
    assert state.current_path.is_empty is True
    assert state.occupied_cells() == frozenset({p2})

    path = Path(waypoints=(p2, GridCoord(x=3, y=3)), total_cost=1.0)
    moved = state.with_updates(current_path=path, state_version=1, updated_at_tick=1)
    assert moved.footprint == footprint
    assert moved.current_path == path
    assert state.current_path == Path()

    with pytest.raises(ValidationError):
        footprint.cell_count = 2  # type: ignore[assignment]

    with pytest.raises(ValidationError):
        SingleCellFootprint.model_validate({"cell_count": 2})
