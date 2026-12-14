"""Unit tests for TaskDefinition and TaskState domain models."""

from __future__ import annotations

import math

import pytest
from pydantic import ValidationError

from edgefleet.domain.geometry import GridCoord
from edgefleet.domain.identifiers import ClaimId, RobotId, TaskId
from edgefleet.domain.task import TaskDefinition, TaskState, TaskStatus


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
