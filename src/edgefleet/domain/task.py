"""Warehouse task definition and lifecycle state snapshot models (FR-026, ADR-014)."""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType
from typing import Final

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictInt,
    TypeAdapter,
    ValidationError,
    model_validator,
)

from edgefleet.domain.geometry import GridCoord
from edgefleet.domain.identifiers import _UNSET, ClaimId, FiniteFloat, RobotId, TaskId, _UnsetType
from edgefleet.domain.timing import SimulationTick

_STRICT_NONNEG_INT_ADAPTER: Final[TypeAdapter[int]] = TypeAdapter(SimulationTick)


class TaskLifecycleError(ValueError):
    """Raised when a task lifecycle initialization or state transition is invalid."""


class TaskStatus(StrEnum):
    """Accepted pickup-and-delivery task lifecycle states (ROADMAP 2.7, FR-026)."""

    CREATED = "created"
    ASSIGNED = "assigned"
    ACCEPTED = "accepted"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


TERMINAL_TASK_STATUSES: Final[frozenset[TaskStatus]] = frozenset(
    {
        TaskStatus.COMPLETED,
        TaskStatus.FAILED,
        TaskStatus.CANCELLED,
    }
)

ALLOWED_TASK_TRANSITIONS: Final[Mapping[TaskStatus, frozenset[TaskStatus]]] = MappingProxyType(
    {
        TaskStatus.CREATED: frozenset({TaskStatus.ASSIGNED, TaskStatus.CANCELLED}),
        TaskStatus.ASSIGNED: frozenset(
            {TaskStatus.ACCEPTED, TaskStatus.FAILED, TaskStatus.CANCELLED}
        ),
        TaskStatus.ACCEPTED: frozenset(
            {TaskStatus.IN_PROGRESS, TaskStatus.FAILED, TaskStatus.CANCELLED}
        ),
        TaskStatus.IN_PROGRESS: frozenset(
            {TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED}
        ),
        TaskStatus.COMPLETED: frozenset(),
        TaskStatus.FAILED: frozenset(),
        TaskStatus.CANCELLED: frozenset(),
    }
)


def is_transition_allowed(current_status: TaskStatus, target_status: TaskStatus) -> bool:
    """Return whether ``current_status -> target_status`` is permitted in Phase 2."""
    return target_status in ALLOWED_TASK_TRANSITIONS.get(current_status, frozenset())


class TaskDefinition(BaseModel):
    """Immutable definition of a warehouse pickup-and-delivery task."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    task_id: TaskId
    pickup_location: GridCoord
    drop_off_location: GridCoord
    priority: StrictInt = Field(default=0, ge=0)
    estimated_work: FiniteFloat = Field(default=1.0, gt=0.0)
    created_at_tick: SimulationTick = 0


class TaskState(BaseModel):
    """Immutable task lifecycle snapshot compatible with ADR-014 ownership epochs.

    Tracks creation tick, last-update tick, lifecycle status, assigned robot
    reference, and monotonic ownership epoch/claim identifiers without implementing
    bidding, quorum certificates, or lease protocols (deferred to Phase 7). New
    snapshots must be constructed through Pydantic validation (for example via
    ``with_updates(...)``, ``transition_task_state(...)``, or
    ``TaskState.model_validate(...)``); never use ``model_copy(update=...)``.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    task_id: TaskId
    status: TaskStatus = TaskStatus.CREATED
    assigned_robot_id: RobotId | None = None
    ownership_epoch: StrictInt = Field(default=0, ge=0)
    claim_id: ClaimId | None = None
    created_at_tick: SimulationTick = 0
    updated_at_tick: SimulationTick = 0

    @model_validator(mode="after")
    def _validate_lifecycle_consistency(self) -> TaskState:
        if self.updated_at_tick < self.created_at_tick:
            msg = (
                f"Task '{self.task_id}' updated_at_tick ({self.updated_at_tick}) "
                f"cannot precede created_at_tick ({self.created_at_tick})."
            )
            raise ValueError(msg)
        if self.status is TaskStatus.CREATED and self.assigned_robot_id is not None:
            msg = "A CREATED task must not have an assigned_robot_id."
            raise ValueError(msg)
        if (
            self.status in {TaskStatus.ASSIGNED, TaskStatus.ACCEPTED, TaskStatus.IN_PROGRESS}
            and self.assigned_robot_id is None
        ):
            msg = f"A task in status '{self.status.value}' must reference an assigned_robot_id."
            raise ValueError(msg)
        return self

    def with_updates(
        self,
        *,
        status: TaskStatus | _UnsetType = _UNSET,
        assigned_robot_id: RobotId | _UnsetType | None = _UNSET,
        ownership_epoch: int | _UnsetType = _UNSET,
        claim_id: ClaimId | _UnsetType | None = _UNSET,
        updated_at_tick: int | _UnsetType = _UNSET,
    ) -> TaskState:
        """Return a new validated ``TaskState`` snapshot with updated fields."""
        payload: dict[str, object] = {
            "task_id": self.task_id,
            "status": self.status if status is _UNSET else status,
            "assigned_robot_id": (
                self.assigned_robot_id if assigned_robot_id is _UNSET else assigned_robot_id
            ),
            "ownership_epoch": (
                self.ownership_epoch if ownership_epoch is _UNSET else ownership_epoch
            ),
            "claim_id": self.claim_id if claim_id is _UNSET else claim_id,
            "created_at_tick": self.created_at_tick,
            "updated_at_tick": (
                self.updated_at_tick if updated_at_tick is _UNSET else updated_at_tick
            ),
        }
        return type(self).model_validate(payload)


def initialize_task_state(definition: TaskDefinition) -> TaskState:
    """Create the initial ``CREATED`` runtime ``TaskState`` for ``definition``."""
    try:
        validated_def = TaskDefinition.model_validate(definition.model_dump())
    except ValidationError as exc:
        msg = f"Invalid TaskDefinition for task state initialization: {exc}"
        raise TaskLifecycleError(msg) from exc

    return TaskState(
        task_id=validated_def.task_id,
        status=TaskStatus.CREATED,
        assigned_robot_id=None,
        ownership_epoch=0,
        claim_id=None,
        created_at_tick=validated_def.created_at_tick,
        updated_at_tick=validated_def.created_at_tick,
    )


def transition_task_state(
    current: TaskState,
    *,
    target_status: TaskStatus,
    at_tick: int,
    assigned_robot_id: RobotId | _UnsetType | None = _UNSET,
    ownership_epoch: int | _UnsetType = _UNSET,
    claim_id: ClaimId | _UnsetType | None = _UNSET,
) -> TaskState:
    """Validate and apply an explicit lifecycle transition without mutating ``current``."""
    try:
        validated_tick = _STRICT_NONNEG_INT_ADAPTER.validate_python(at_tick)
    except ValidationError as exc:
        msg = f"Invalid transition tick '{at_tick}': {exc}"
        raise TaskLifecycleError(msg) from exc

    if validated_tick < current.created_at_tick:
        msg = (
            f"Task '{current.task_id}' cannot transition at tick {validated_tick} "
            f"before created_at_tick={current.created_at_tick}."
        )
        raise TaskLifecycleError(msg)

    if validated_tick < current.updated_at_tick:
        msg = (
            f"Task '{current.task_id}' transition tick {validated_tick} "
            f"cannot precede updated_at_tick={current.updated_at_tick}."
        )
        raise TaskLifecycleError(msg)

    if not is_transition_allowed(current.status, target_status):
        msg = (
            f"Task '{current.task_id}' cannot transition from "
            f"'{current.status.value}' to '{target_status.value}'."
        )
        raise TaskLifecycleError(msg)

    next_robot_id: RobotId | None
    if current.status is TaskStatus.CREATED and target_status is TaskStatus.ASSIGNED:
        if assigned_robot_id is _UNSET or assigned_robot_id is None:
            msg = (
                f"Task '{current.task_id}' transition CREATED -> ASSIGNED "
                "requires an explicit assigned_robot_id."
            )
            raise TaskLifecycleError(msg)
        next_robot_id = assigned_robot_id
    elif current.status is TaskStatus.CREATED and target_status is TaskStatus.CANCELLED:
        if assigned_robot_id is not _UNSET and assigned_robot_id is not None:
            msg = (
                f"Task '{current.task_id}' transition CREATED -> CANCELLED "
                "cannot supply a non-None assigned_robot_id."
            )
            raise TaskLifecycleError(msg)
        next_robot_id = None
    else:
        if assigned_robot_id is not _UNSET and assigned_robot_id != current.assigned_robot_id:
            msg = (
                f"Task '{current.task_id}' transition {current.status.value} -> "
                f"{target_status.value} cannot change assigned_robot_id from "
                f"'{current.assigned_robot_id}' to '{assigned_robot_id}'."
            )
            raise TaskLifecycleError(msg)
        next_robot_id = current.assigned_robot_id

    next_epoch: int
    if ownership_epoch is _UNSET:
        next_epoch = current.ownership_epoch
    else:
        try:
            validated_epoch = _STRICT_NONNEG_INT_ADAPTER.validate_python(ownership_epoch)
        except ValidationError as exc:
            msg = f"Invalid ownership_epoch '{ownership_epoch}': {exc}"
            raise TaskLifecycleError(msg) from exc
        if validated_epoch < current.ownership_epoch:
            msg = (
                f"Task '{current.task_id}' ownership_epoch={validated_epoch} "
                f"cannot decrease below {current.ownership_epoch}."
            )
            raise TaskLifecycleError(msg)
        next_epoch = validated_epoch

    next_claim_id: ClaimId | None = (
        current.claim_id if isinstance(claim_id, _UnsetType) else claim_id
    )

    try:
        return current.with_updates(
            status=target_status,
            assigned_robot_id=next_robot_id,
            ownership_epoch=next_epoch,
            claim_id=next_claim_id,
            updated_at_tick=validated_tick,
        )
    except ValidationError as exc:
        msg = f"Task '{current.task_id}' transition failed validation: {exc}"
        raise TaskLifecycleError(msg) from exc
