"""Unit tests for TaskDefinition and TaskState domain models."""

from __future__ import annotations

import math

import pytest
from pydantic import ValidationError

from edgefleet.domain.geometry import GridCoord
from edgefleet.domain.identifiers import ClaimId, RobotId, TaskId
from edgefleet.domain.task import (
    TERMINAL_TASK_STATUSES,
    TaskDefinition,
    TaskLifecycleError,
    TaskState,
    TaskStatus,
    initialize_task_state,
    is_transition_allowed,
    transition_task_state,
)


def test_valid_task_definition_and_lifecycle_states() -> None:
    task_def = TaskDefinition(
        task_id=TaskId("task-01"),
        pickup_location=GridCoord(x=0, y=0),
        drop_off_location=GridCoord(x=4, y=3),
        priority=2,
        estimated_work=12.5,
        created_at_tick=1,
    )
    assert task_def.priority == 2

    created = TaskState(task_id=task_def.task_id)
    assert created.status is TaskStatus.CREATED

    active = created.with_updates(
        status=TaskStatus.IN_PROGRESS,
        assigned_robot_id=RobotId("robot-01"),
        ownership_epoch=1,
        claim_id=ClaimId("claim-1"),
        updated_at_tick=4,
    )
    assert active is not created
    assert created.status is TaskStatus.CREATED
    assert created.assigned_robot_id is None
    assert active.task_id == created.task_id
    assert active.ownership_epoch == 1
    assert TaskState.model_validate_json(active.model_dump_json()) == active


@pytest.mark.parametrize("status", list(TaskStatus))
def test_all_task_lifecycle_enum_values(status: TaskStatus) -> None:
    assigned = None if status is TaskStatus.CREATED else RobotId("r1")
    state = TaskState(task_id=TaskId("t1"), status=status, assigned_robot_id=assigned)
    assert state.status is status


def test_invalid_task_inputs_and_lifecycle_invariants_rejected() -> None:
    with pytest.raises(ValidationError):
        TaskDefinition(
            task_id=TaskId("t1"),
            pickup_location=(0, 0),  # type: ignore[arg-type]
            drop_off_location=GridCoord(x=1, y=1),
        )

    with pytest.raises(ValidationError):
        TaskDefinition(
            task_id=TaskId("t1"),
            pickup_location=GridCoord(x=0, y=0),
            drop_off_location=GridCoord(x=1, y=1),
            priority=-1,
        )

    with pytest.raises(ValidationError):
        TaskDefinition(
            task_id=TaskId("t1"),
            pickup_location=GridCoord(x=0, y=0),
            drop_off_location=GridCoord(x=1, y=1),
            estimated_work=0.0,
        )

    with pytest.raises(ValidationError):
        TaskDefinition(
            task_id=TaskId("t1"),
            pickup_location=GridCoord(x=0, y=0),
            drop_off_location=GridCoord(x=1, y=1),
            estimated_work=math.inf,
        )

    with pytest.raises(ValidationError):
        TaskState(
            task_id=TaskId("t1"),
            status=TaskStatus.CREATED,
            assigned_robot_id=RobotId("r1"),
        )

    with pytest.raises(ValidationError):
        TaskState(
            task_id=TaskId("t1"),
            status=TaskStatus.IN_PROGRESS,
            assigned_robot_id=None,
        )


def test_validated_task_state_replacement_rejects_invalid_updates() -> None:
    created = TaskState(task_id=TaskId("task-01"), ownership_epoch=0, updated_at_tick=1)
    assigned = created.with_updates(
        status=TaskStatus.ASSIGNED,
        assigned_robot_id=RobotId("robot-01"),
        ownership_epoch=1,
        updated_at_tick=2,
    )
    assert assigned.status is TaskStatus.ASSIGNED
    assert created.status is TaskStatus.CREATED

    with pytest.raises(ValidationError):
        created.with_updates(status="invalid_status")  # type: ignore[arg-type]

    with pytest.raises(ValidationError):
        created.with_updates(status=TaskStatus.ASSIGNED)

    with pytest.raises(ValidationError):
        assigned.with_updates(status=TaskStatus.CREATED)

    with pytest.raises(ValidationError):
        assigned.with_updates(ownership_epoch=-1)

    with pytest.raises(ValidationError):
        TaskState.model_validate({**assigned.model_dump(), "unknown_field": "x"})

    with pytest.raises(TypeError):
        assigned.with_updates(unknown_field="x")  # type: ignore[call-arg]


def test_task_lifecycle_initialization_and_full_happy_path() -> None:
    task_def = TaskDefinition(
        task_id=TaskId("task-01"),
        pickup_location=GridCoord(x=0, y=0),
        drop_off_location=GridCoord(x=4, y=3),
        created_at_tick=2,
    )
    created = initialize_task_state(task_def)
    assert created.status is TaskStatus.CREATED
    assert created.created_at_tick == 2
    assert created.updated_at_tick == 2
    assert created.assigned_robot_id is None
    assert created.ownership_epoch == 0

    assigned = transition_task_state(
        created,
        target_status=TaskStatus.ASSIGNED,
        at_tick=2,
        assigned_robot_id=RobotId("robot-01"),
        ownership_epoch=1,
        claim_id=ClaimId("claim-1"),
    )
    assert created.status is TaskStatus.CREATED
    assert assigned.status is TaskStatus.ASSIGNED
    assert assigned.assigned_robot_id == RobotId("robot-01")
    assert assigned.created_at_tick == 2
    assert assigned.updated_at_tick == 2
    assert assigned.ownership_epoch == 1
    assert assigned.claim_id == ClaimId("claim-1")

    accepted = transition_task_state(assigned, target_status=TaskStatus.ACCEPTED, at_tick=3)
    assert accepted.status is TaskStatus.ACCEPTED
    assert accepted.assigned_robot_id == RobotId("robot-01")
    assert accepted.updated_at_tick == 3

    in_progress = transition_task_state(accepted, target_status=TaskStatus.IN_PROGRESS, at_tick=4)
    assert in_progress.status is TaskStatus.IN_PROGRESS
    assert in_progress.updated_at_tick == 4

    completed = transition_task_state(in_progress, target_status=TaskStatus.COMPLETED, at_tick=9)
    assert completed.status is TaskStatus.COMPLETED
    assert completed.assigned_robot_id == RobotId("robot-01")
    assert completed.created_at_tick == 2
    assert completed.updated_at_tick == 9


@pytest.mark.parametrize(
    "source_status",
    [TaskStatus.ASSIGNED, TaskStatus.ACCEPTED, TaskStatus.IN_PROGRESS],
)
@pytest.mark.parametrize("terminal_status", [TaskStatus.FAILED, TaskStatus.CANCELLED])
def test_active_tasks_can_fail_or_cancel(
    source_status: TaskStatus,
    terminal_status: TaskStatus,
) -> None:
    state = TaskState(
        task_id=TaskId("task-02"),
        status=source_status,
        assigned_robot_id=RobotId("robot-01"),
        created_at_tick=0,
        updated_at_tick=1,
    )
    ended = transition_task_state(state, target_status=terminal_status, at_tick=2)
    assert ended.status is terminal_status
    assert ended.assigned_robot_id == RobotId("robot-01")
    assert ended.updated_at_tick == 2


def test_created_task_can_cancel_without_robot() -> None:
    created = initialize_task_state(
        TaskDefinition(
            task_id=TaskId("task-03"),
            pickup_location=GridCoord(x=0, y=0),
            drop_off_location=GridCoord(x=1, y=1),
            created_at_tick=0,
        )
    )
    cancelled = transition_task_state(created, target_status=TaskStatus.CANCELLED, at_tick=0)
    assert cancelled.status is TaskStatus.CANCELLED
    assert cancelled.assigned_robot_id is None


@pytest.mark.parametrize("terminal_status", sorted(TERMINAL_TASK_STATUSES))
def test_terminal_states_cannot_transition_to_any_status(terminal_status: TaskStatus) -> None:
    terminal = TaskState(
        task_id=TaskId("task-term"),
        status=terminal_status,
        assigned_robot_id=RobotId("robot-01"),
        created_at_tick=0,
        updated_at_tick=5,
    )
    for target in TaskStatus:
        assert is_transition_allowed(terminal_status, target) is False
        with pytest.raises(TaskLifecycleError):
            transition_task_state(
                terminal,
                target_status=target,
                at_tick=6,
                assigned_robot_id=RobotId("robot-02"),
            )


def test_invalid_transitions_ticks_and_ownership_rejected() -> None:
    created = TaskState(
        task_id=TaskId("task-04"),
        created_at_tick=3,
        updated_at_tick=3,
        ownership_epoch=1,
    )

    # Skipped / disallowed transitions
    for bad_target in (
        TaskStatus.ACCEPTED,
        TaskStatus.IN_PROGRESS,
        TaskStatus.COMPLETED,
        TaskStatus.FAILED,
    ):
        with pytest.raises(TaskLifecycleError):
            transition_task_state(
                created,
                target_status=bad_target,
                at_tick=3,
                assigned_robot_id=RobotId("robot-01"),
            )

    # Assigning without explicit robot rejected
    with pytest.raises(TaskLifecycleError, match="assigned_robot_id"):
        transition_task_state(created, target_status=TaskStatus.ASSIGNED, at_tick=3)

    # Cancelling CREATED with an assigned_robot_id rejected
    with pytest.raises(TaskLifecycleError):
        transition_task_state(
            created,
            target_status=TaskStatus.CANCELLED,
            at_tick=3,
            assigned_robot_id=RobotId("robot-01"),
        )

    # Transition before created_at_tick / negative / boolean / backward ticks rejected
    for bad_tick in (2, -1, True):
        with pytest.raises(TaskLifecycleError):
            transition_task_state(
                created,
                target_status=TaskStatus.ASSIGNED,
                at_tick=bad_tick,
                assigned_robot_id=RobotId("robot-01"),
            )

    # Decreasing ownership_epoch rejected
    with pytest.raises(TaskLifecycleError, match="ownership_epoch"):
        transition_task_state(
            created,
            target_status=TaskStatus.ASSIGNED,
            at_tick=4,
            assigned_robot_id=RobotId("robot-01"),
            ownership_epoch=0,
        )

    # Assigned state cannot silently swap robot or backtrack to CREATED
    assigned = transition_task_state(
        created,
        target_status=TaskStatus.ASSIGNED,
        at_tick=4,
        assigned_robot_id=RobotId("robot-01"),
    )
    with pytest.raises(TaskLifecycleError):
        transition_task_state(assigned, target_status=TaskStatus.CREATED, at_tick=5)
    with pytest.raises(TaskLifecycleError):
        transition_task_state(
            assigned,
            target_status=TaskStatus.ACCEPTED,
            at_tick=5,
            assigned_robot_id=RobotId("robot-02"),
        )
    with pytest.raises(TaskLifecycleError):
        transition_task_state(assigned, target_status=TaskStatus.ACCEPTED, at_tick=3)
    with pytest.raises(ValidationError):
        TaskState(
            task_id=TaskId("task-bad-tick"),
            created_at_tick=5,
            updated_at_tick=4,
        )

    # TaskState claim_id clear and frozen immutability checks.
    with_claim = assigned.with_updates(claim_id=ClaimId("c-9"), updated_at_tick=5)
    assert with_claim.claim_id == ClaimId("c-9")
    cleared_claim = with_claim.with_updates(claim_id=None, updated_at_tick=6)
    assert cleared_claim.claim_id is None
    with pytest.raises(ValidationError):
        cleared_claim.ownership_epoch = 99
