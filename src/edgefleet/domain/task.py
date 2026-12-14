"""Warehouse task definition and lifecycle state snapshot models (FR-026, ADR-014)."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator

from edgefleet.domain.geometry import GridCoord
from edgefleet.domain.identifiers import _UNSET, ClaimId, FiniteFloat, RobotId, TaskId, _UnsetType
from edgefleet.domain.timing import SimulationTick


class TaskStatus(StrEnum):
    """Accepted pickup-and-delivery task lifecycle states (ROADMAP 2.7, FR-026)."""

    CREATED = "created"
    ASSIGNED = "assigned"
    ACCEPTED = "accepted"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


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

    Tracks current lifecycle status, assigned robot reference, and monotonic
    ownership epoch/claim identifiers without implementing bidding, quorum, or
    lease protocols (deferred to Phase 7). New snapshots must be constructed through
    Pydantic validation (for example via ``with_updates(...)`` or
    ``TaskState.model_validate(...)``); never use ``model_copy(update=...)``.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    task_id: TaskId
    status: TaskStatus = TaskStatus.CREATED
    assigned_robot_id: RobotId | None = None
    ownership_epoch: StrictInt = Field(default=0, ge=0)
    claim_id: ClaimId | None = None
    updated_at_tick: SimulationTick = 0

    @model_validator(mode="after")
    def _validate_lifecycle_consistency(self) -> TaskState:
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
            "updated_at_tick": (
                self.updated_at_tick if updated_at_tick is _UNSET else updated_at_tick
            ),
        }
        return type(self).model_validate(payload)
