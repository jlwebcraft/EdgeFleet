"""Runtime task initialization and validated lifecycle transition helpers (Roadmap 2.7)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Final

from pydantic import BaseModel, ConfigDict, Field, StrictInt, ValidationError, model_validator

from edgefleet.domain.identifiers import _UNSET, ClaimId, RobotId, TaskId, _UnsetType
from edgefleet.domain.robot import RobotAvailability
from edgefleet.domain.task import (
    TaskDefinition,
    TaskLifecycleError,
    TaskState,
    TaskStatus,
    initialize_task_state,
)
from edgefleet.domain.timing import SimulationTick
from edgefleet.scenarios import WarehouseScenario

_NON_NULLABLE_TASK_CMD_FIELDS: Final[tuple[str, ...]] = (
    "task_id",
    "target_status",
    "at_tick",
    "ownership_epoch",
    "robot_availability",
)


class TaskInitializationError(ValueError):
    """Raised when runtime task states cannot be initialized deterministically."""


class TaskStateUpdateError(TaskLifecycleError):
    """Raised when a runtime task transition or cross-entity update fails."""


class TaskTransitionCommand(BaseModel):
    """Typed request describing one explicit task lifecycle transition."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    task_id: TaskId
    target_status: TaskStatus
    at_tick: SimulationTick | None = None
    assigned_robot_id: RobotId | None = None
    ownership_epoch: StrictInt | None = Field(default=None, ge=0)
    claim_id: ClaimId | None = None
    robot_availability: RobotAvailability | None = None

    @model_validator(mode="after")
    def _reject_explicit_nulls(self) -> TaskTransitionCommand:
        for field_name in _NON_NULLABLE_TASK_CMD_FIELDS:
            if field_name in self.model_fields_set and getattr(self, field_name) is None:
                msg = f"TaskTransitionCommand field '{field_name}' cannot be explicitly None."
                raise ValueError(msg)
        return self

    @classmethod
    def from_args(
        cls,
        *,
        task_id: TaskId,
        target_status: TaskStatus,
        at_tick: int | None = None,
        assigned_robot_id: RobotId | _UnsetType | None = _UNSET,
        ownership_epoch: int | _UnsetType = _UNSET,
        claim_id: ClaimId | _UnsetType | None = _UNSET,
        robot_availability: RobotAvailability | _UnsetType = _UNSET,
    ) -> TaskTransitionCommand:
        """Construct a ``TaskTransitionCommand`` preserving ``_UNSET`` optional fields."""
        payload: dict[str, object] = {
            "task_id": task_id,
            "target_status": target_status,
        }
        if at_tick is not None:
            payload["at_tick"] = at_tick
        if not isinstance(assigned_robot_id, _UnsetType):
            payload["assigned_robot_id"] = assigned_robot_id
        if not isinstance(ownership_epoch, _UnsetType):
            payload["ownership_epoch"] = ownership_epoch
        if not isinstance(claim_id, _UnsetType):
            payload["claim_id"] = claim_id
        if not isinstance(robot_availability, _UnsetType):
            payload["robot_availability"] = robot_availability
        try:
            return cls.model_validate(payload)
        except ValidationError as exc:
            msg = f"Invalid TaskTransitionCommand for task '{task_id}': {exc}"
            raise TaskStateUpdateError(msg) from exc


def initialize_tasks(definitions: Sequence[TaskDefinition]) -> tuple[TaskState, ...]:
    """Initialize a deterministic, sorted tuple of ``CREATED`` ``TaskState`` snapshots.

    Rejects duplicate ``TaskId``s and invalid ``TaskDefinition`` inputs, preserving
    each task definition's ``created_at_tick`` cleanly.
    """
    seen_ids: set[TaskId] = set()
    initialized: list[TaskState] = []

    for index, raw_defn in enumerate(definitions):
        try:
            defn = TaskDefinition.model_validate(raw_defn.model_dump())
        except ValidationError as exc:
            msg = f"Invalid TaskDefinition at index {index}: {exc}"
            raise TaskInitializationError(msg) from exc

        if defn.task_id in seen_ids:
            msg = f"Duplicate TaskId '{defn.task_id}' during task initialization."
            raise TaskInitializationError(msg)
        seen_ids.add(defn.task_id)

        try:
            initialized.append(initialize_task_state(defn))
        except TaskLifecycleError as exc:
            msg = f"Failed to initialize TaskState for '{defn.task_id}': {exc}"
            raise TaskInitializationError(msg) from exc

    initialized.sort(key=lambda state: state.task_id)
    return tuple(initialized)


def initialize_tasks_from_scenario(scenario: WarehouseScenario) -> tuple[TaskState, ...]:
    """Deterministically initialize runtime ``TaskState`` snapshots from ``WarehouseScenario``."""
    try:
        validated_scenario = WarehouseScenario.model_validate(scenario.model_dump())
    except ValidationError as exc:
        msg = f"Invalid WarehouseScenario passed to task initialization: {exc}"
        raise TaskInitializationError(msg) from exc

    return initialize_tasks(validated_scenario.tasks)
