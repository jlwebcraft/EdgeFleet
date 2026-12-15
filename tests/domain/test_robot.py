"""Unit tests for RobotDefinition and RobotState domain models."""

from __future__ import annotations

import math

import pytest
from pydantic import ValidationError

from edgefleet.domain.geometry import GridCoord
from edgefleet.domain.identifiers import RobotId, TaskId
from edgefleet.domain.navigation import Path
from edgefleet.domain.robot import (
    ALLOWED_ROBOT_AVAILABILITY_TRANSITIONS,
    FootprintModel,
    RobotAvailability,
    RobotDefinition,
    RobotHealthStatus,
    RobotLifecycleError,
    RobotState,
    SingleCellFootprint,
    is_robot_availability_transition_allowed,
    transition_robot_availability,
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


def test_robot_availability_transition_graph_is_complete_and_immutable() -> None:
    assert set(ALLOWED_ROBOT_AVAILABILITY_TRANSITIONS.keys()) == set(RobotAvailability)
    with pytest.raises(TypeError):
        ALLOWED_ROBOT_AVAILABILITY_TRANSITIONS[RobotAvailability.IDLE] = frozenset()  # type: ignore[index]

    expected: dict[RobotAvailability, set[RobotAvailability]] = {
        RobotAvailability.IDLE: {
            RobotAvailability.ASSIGNED,
            RobotAvailability.CHARGING,
            RobotAvailability.FAILED,
            RobotAvailability.OFFLINE,
        },
        RobotAvailability.ASSIGNED: {
            RobotAvailability.NAVIGATING,
            RobotAvailability.BLOCKED,
            RobotAvailability.IDLE,
            RobotAvailability.FAILED,
            RobotAvailability.OFFLINE,
        },
        RobotAvailability.NAVIGATING: {
            RobotAvailability.BLOCKED,
            RobotAvailability.CHARGING,
            RobotAvailability.IDLE,
            RobotAvailability.FAILED,
            RobotAvailability.OFFLINE,
        },
        RobotAvailability.BLOCKED: {
            RobotAvailability.NAVIGATING,
            RobotAvailability.ASSIGNED,
            RobotAvailability.CHARGING,
            RobotAvailability.IDLE,
            RobotAvailability.FAILED,
            RobotAvailability.OFFLINE,
        },
        RobotAvailability.CHARGING: {
            RobotAvailability.IDLE,
            RobotAvailability.FAILED,
            RobotAvailability.OFFLINE,
        },
        RobotAvailability.FAILED: {
            RobotAvailability.IDLE,
            RobotAvailability.OFFLINE,
        },
        RobotAvailability.OFFLINE: {
            RobotAvailability.IDLE,
            RobotAvailability.FAILED,
        },
    }

    for source in RobotAvailability:
        assert ALLOWED_ROBOT_AVAILABILITY_TRANSITIONS[source] == frozenset(expected[source])
        for target in RobotAvailability:
            assert is_robot_availability_transition_allowed(source, target) is (
                target in expected[source]
            )

    assert is_robot_availability_transition_allowed("idle", RobotAvailability.ASSIGNED) is False  # type: ignore[arg-type]
    assert is_robot_availability_transition_allowed(RobotAvailability.IDLE, "assigned") is False  # type: ignore[arg-type]


def test_transition_robot_availability_legal_paths_and_field_preservation() -> None:
    path = Path(waypoints=(GridCoord(x=1, y=2), GridCoord(x=2, y=2)), total_cost=1.0)
    idle = RobotState(
        robot_id=RobotId("robot-01"),
        position=GridCoord(x=1, y=2),
        battery_level=72.5,
        battery_capacity=100.0,
        health=RobotHealthStatus.HEALTHY,
        availability=RobotAvailability.IDLE,
        current_path=path,
        state_version=0,
        updated_at_tick=1,
    )

    assigned = transition_robot_availability(
        idle,
        target_availability=RobotAvailability.ASSIGNED,
        at_tick=2,
        current_task_id=TaskId("task-01"),
    )
    assert idle.availability is RobotAvailability.IDLE
    assert idle.current_task_id is None
    assert assigned.availability is RobotAvailability.ASSIGNED
    assert assigned.current_task_id == TaskId("task-01")
    assert assigned.state_version == 1
    assert assigned.updated_at_tick == 2
    assert assigned.position == idle.position
    assert assigned.battery_level == 72.5
    assert assigned.battery_capacity == 100.0
    assert assigned.footprint == idle.footprint
    assert assigned.current_path == path
    assert assigned.health is RobotHealthStatus.HEALTHY

    navigating = transition_robot_availability(
        assigned,
        target_availability=RobotAvailability.NAVIGATING,
        at_tick=2,
    )
    assert navigating.availability is RobotAvailability.NAVIGATING
    assert navigating.current_task_id == TaskId("task-01")
    assert navigating.state_version == 2
    assert navigating.updated_at_tick == 2

    blocked = transition_robot_availability(
        navigating,
        target_availability=RobotAvailability.BLOCKED,
        at_tick=3,
    )
    assert blocked.availability is RobotAvailability.BLOCKED
    assert blocked.current_task_id == TaskId("task-01")
    assert blocked.state_version == 3

    resumed = transition_robot_availability(
        blocked,
        target_availability=RobotAvailability.NAVIGATING,
        at_tick=4,
    )
    assert resumed.availability is RobotAvailability.NAVIGATING
    assert resumed.state_version == 4

    charging = transition_robot_availability(
        resumed,
        target_availability=RobotAvailability.CHARGING,
        at_tick=5,
        current_task_id=None,
    )
    assert charging.availability is RobotAvailability.CHARGING
    assert charging.current_task_id is None
    assert charging.state_version == 5

    failed = transition_robot_availability(
        charging,
        target_availability=RobotAvailability.FAILED,
        at_tick=6,
        health=RobotHealthStatus.FAILED,
    )
    assert failed.availability is RobotAvailability.FAILED
    assert failed.health is RobotHealthStatus.FAILED
    assert failed.state_version == 6

    offline = transition_robot_availability(
        failed,
        target_availability=RobotAvailability.OFFLINE,
        at_tick=7,
    )
    assert offline.availability is RobotAvailability.OFFLINE
    assert offline.state_version == 7

    recovered_idle = transition_robot_availability(
        offline,
        target_availability=RobotAvailability.IDLE,
        at_tick=8,
        health=RobotHealthStatus.HEALTHY,
    )
    assert recovered_idle.availability is RobotAvailability.IDLE
    assert recovered_idle.current_task_id is None
    assert recovered_idle.health is RobotHealthStatus.HEALTHY
    assert recovered_idle.state_version == 8
    assert recovered_idle.updated_at_tick == 8


@pytest.mark.parametrize(
    ("source", "target"),
    [
        (RobotAvailability.IDLE, RobotAvailability.IDLE),
        (RobotAvailability.IDLE, RobotAvailability.NAVIGATING),
        (RobotAvailability.IDLE, RobotAvailability.BLOCKED),
        (RobotAvailability.ASSIGNED, RobotAvailability.CHARGING),
        (RobotAvailability.NAVIGATING, RobotAvailability.ASSIGNED),
        (RobotAvailability.CHARGING, RobotAvailability.ASSIGNED),
        (RobotAvailability.CHARGING, RobotAvailability.NAVIGATING),
        (RobotAvailability.CHARGING, RobotAvailability.BLOCKED),
        (RobotAvailability.FAILED, RobotAvailability.NAVIGATING),
        (RobotAvailability.FAILED, RobotAvailability.CHARGING),
        (RobotAvailability.FAILED, RobotAvailability.ASSIGNED),
        (RobotAvailability.FAILED, RobotAvailability.BLOCKED),
        (RobotAvailability.OFFLINE, RobotAvailability.ASSIGNED),
        (RobotAvailability.OFFLINE, RobotAvailability.NAVIGATING),
        (RobotAvailability.OFFLINE, RobotAvailability.BLOCKED),
        (RobotAvailability.OFFLINE, RobotAvailability.CHARGING),
    ],
)
def test_transition_robot_availability_rejects_disallowed_transitions(
    source: RobotAvailability,
    target: RobotAvailability,
) -> None:
    task_ref = None if source is RobotAvailability.IDLE else TaskId("task-99")
    state = RobotState(
        robot_id=RobotId("robot-02"),
        position=GridCoord(x=0, y=0),
        battery_level=50.0,
        availability=source,
        current_task_id=task_ref,
        state_version=2,
        updated_at_tick=5,
    )
    with pytest.raises(RobotLifecycleError):
        transition_robot_availability(
            state,
            target_availability=target,
            at_tick=6,
            current_task_id=None if target is RobotAvailability.IDLE else TaskId("task-99"),
        )


def test_transition_robot_availability_guards_ticks_task_release_and_validation() -> None:
    assigned = RobotState(
        robot_id=RobotId("robot-03"),
        position=GridCoord(x=1, y=1),
        battery_level=60.0,
        availability=RobotAvailability.ASSIGNED,
        current_task_id=TaskId("task-01"),
        state_version=1,
        updated_at_tick=4,
    )

    # Active task is not silently cleared when transitioning to IDLE.
    with pytest.raises(RobotLifecycleError, match="current_task_id=None"):
        transition_robot_availability(
            assigned,
            target_availability=RobotAvailability.IDLE,
            at_tick=4,
        )

    # Supplying non-None current_task_id when transitioning to IDLE is rejected.
    with pytest.raises(RobotLifecycleError, match="cannot retain"):
        transition_robot_availability(
            assigned,
            target_availability=RobotAvailability.IDLE,
            at_tick=4,
            current_task_id=TaskId("task-01"),
        )

    # Backwards ticks and invalid tick types rejected.
    with pytest.raises(RobotLifecycleError, match="precede updated_at_tick=4"):
        transition_robot_availability(
            assigned,
            target_availability=RobotAvailability.NAVIGATING,
            at_tick=3,
        )
    for bad_tick in (-1, True, 4.5, "5"):
        with pytest.raises(RobotLifecycleError, match="Invalid transition tick"):
            transition_robot_availability(
                assigned,
                target_availability=RobotAvailability.NAVIGATING,
                at_tick=bad_tick,  # type: ignore[arg-type]
            )

    # Non-enum target rejected.
    with pytest.raises(RobotLifecycleError, match="RobotAvailability enum member"):
        transition_robot_availability(
            assigned,
            target_availability="navigating",  # type: ignore[arg-type]
            at_tick=4,
        )

    # Corrupted model_construct input reconstructed & rejected rather than trusted.
    corrupted = RobotState.model_construct(
        robot_id=RobotId("robot-03"),
        position=GridCoord(x=1, y=1),
        footprint=SingleCellFootprint(),
        battery_level=150.0,
        battery_capacity=100.0,
        health=RobotHealthStatus.HEALTHY,
        availability=RobotAvailability.IDLE,
        current_task_id=None,
        current_path=Path(),
        state_version=0,
        updated_at_tick=0,
    )
    with pytest.raises(RobotLifecycleError, match="Invalid RobotState"):
        transition_robot_availability(
            corrupted,
            target_availability=RobotAvailability.ASSIGNED,
            at_tick=1,
        )


def test_offline_to_failed_and_excluded_direct_reassignments_contract() -> None:
    path = Path(waypoints=(GridCoord(x=2, y=1), GridCoord(x=3, y=1)), total_cost=1.0)
    offline_with_task = RobotState(
        robot_id=RobotId("robot-09"),
        position=GridCoord(x=2, y=1),
        battery_level=42.5,
        battery_capacity=100.0,
        health=RobotHealthStatus.DEGRADED,
        availability=RobotAvailability.OFFLINE,
        current_task_id=TaskId("task-07"),
        current_path=path,
        state_version=4,
        updated_at_tick=10,
    )
    offline_snapshot_before = offline_with_task.model_dump()

    # OFFLINE -> FAILED succeeds while preserving identity, pose, battery, footprint, task, health.
    failed_preserved = transition_robot_availability(
        offline_with_task,
        target_availability=RobotAvailability.FAILED,
        at_tick=12,
    )
    assert offline_with_task.model_dump() == offline_snapshot_before
    assert failed_preserved.availability is RobotAvailability.FAILED
    assert failed_preserved.state_version == 5
    assert failed_preserved.updated_at_tick == 12
    assert failed_preserved.robot_id == offline_with_task.robot_id
    assert failed_preserved.position == offline_with_task.position
    assert failed_preserved.battery_level == 42.5
    assert failed_preserved.battery_capacity == 100.0
    assert failed_preserved.footprint == offline_with_task.footprint
    assert failed_preserved.current_task_id == TaskId("task-07")
    assert failed_preserved.current_path == path
    assert failed_preserved.health is RobotHealthStatus.DEGRADED

    # OFFLINE -> FAILED also supports explicit health and explicit task clearing.
    failed_updated = transition_robot_availability(
        offline_with_task,
        target_availability=RobotAvailability.FAILED,
        at_tick=13,
        current_task_id=None,
        health=RobotHealthStatus.FAILED,
    )
    assert failed_updated.availability is RobotAvailability.FAILED
    assert failed_updated.state_version == 5
    assert failed_updated.updated_at_tick == 13
    assert failed_updated.current_task_id is None
    assert failed_updated.health is RobotHealthStatus.FAILED

    # NAVIGATING -> ASSIGNED is explicitly rejected without mutating original snapshot.
    navigating = RobotState(
        robot_id=RobotId("robot-10"),
        position=GridCoord(x=1, y=0),
        battery_level=80.0,
        availability=RobotAvailability.NAVIGATING,
        current_task_id=TaskId("task-08"),
        state_version=3,
        updated_at_tick=6,
    )
    nav_before = navigating.model_dump()
    with pytest.raises(RobotLifecycleError, match="cannot transition availability"):
        transition_robot_availability(
            navigating,
            target_availability=RobotAvailability.ASSIGNED,
            at_tick=7,
            current_task_id=TaskId("task-09"),
        )
    assert navigating.model_dump() == nav_before

    # CHARGING -> ASSIGNED is explicitly rejected without mutating original snapshot.
    charging = RobotState(
        robot_id=RobotId("robot-11"),
        position=GridCoord(x=0, y=2),
        battery_level=55.0,
        availability=RobotAvailability.CHARGING,
        state_version=2,
        updated_at_tick=5,
    )
    charging_before = charging.model_dump()
    with pytest.raises(RobotLifecycleError, match="cannot transition availability"):
        transition_robot_availability(
            charging,
            target_availability=RobotAvailability.ASSIGNED,
            at_tick=6,
            current_task_id=TaskId("task-10"),
        )
    assert charging.model_dump() == charging_before
