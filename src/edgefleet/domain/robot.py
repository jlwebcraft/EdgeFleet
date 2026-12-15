"""Robot footprint contracts, static definitions, and evolving state snapshots."""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType
from typing import Final, Literal, Protocol, cast, runtime_checkable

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
from edgefleet.domain.identifiers import _UNSET, FiniteFloat, RobotId, TaskId, _UnsetType
from edgefleet.domain.navigation import Path
from edgefleet.domain.timing import SimulationTick


@runtime_checkable
class FootprintModel(Protocol):
    """Extensible spatial footprint contract mapping a robot position to occupied grid cells."""

    @property
    def cell_count(self) -> int:
        """Return the number of grid cells occupied by this footprint."""

    def occupied_cells(self, position: GridCoord) -> frozenset[GridCoord]:
        """Return the immutable set of grid cells occupied when centered at ``position``."""


class SingleCellFootprint(BaseModel):
    """Default 1x1 single-cell occupancy footprint model per ADR-003."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    cell_count: Literal[1] = 1

    def occupied_cells(self, position: GridCoord) -> frozenset[GridCoord]:
        """Return the single grid cell occupied by an MVP robot at ``position``."""
        return frozenset({position})


class RobotAvailability(StrEnum):
    """Supported robot agent availability and lifecycle states (FR-008)."""

    IDLE = "idle"
    ASSIGNED = "assigned"
    NAVIGATING = "navigating"
    BLOCKED = "blocked"
    CHARGING = "charging"
    FAILED = "failed"
    OFFLINE = "offline"


class RobotHealthStatus(StrEnum):
    """Operational health classification of an AMR."""

    HEALTHY = "healthy"
    DEGRADED = "degraded"
    LOW_BATTERY = "low_battery"
    FAILED = "failed"


class RobotDefinition(BaseModel):
    """Immutable static configuration for a robot in a simulation scenario.

    Follows ADR-003 single-cell (1x1) grid footprint semantics for the MVP.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    robot_id: RobotId
    initial_position: GridCoord
    footprint: SingleCellFootprint = Field(default_factory=SingleCellFootprint)
    battery_capacity: FiniteFloat = Field(default=100.0, gt=0.0)
    initial_battery: FiniteFloat = Field(default=100.0, ge=0.0)
    low_battery_threshold: FiniteFloat = Field(default=20.0, ge=0.0)

    @model_validator(mode="after")
    def _validate_battery_bounds(self) -> RobotDefinition:
        if self.initial_battery > self.battery_capacity:
            msg = "initial_battery must not exceed battery_capacity."
            raise ValueError(msg)
        if self.low_battery_threshold > self.battery_capacity:
            msg = "low_battery_threshold must not exceed battery_capacity."
            raise ValueError(msg)
        return self


class RobotState(BaseModel):
    """Immutable point-in-time robot state snapshot.

    New snapshots must be constructed through Pydantic validation (for example via
    ``with_updates(...)`` or ``RobotState.model_validate(...)``). Never use
    ``model_copy(update=...)`` for domain state changes because it bypasses field
    and cross-field validators.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    robot_id: RobotId
    position: GridCoord
    footprint: SingleCellFootprint = Field(default_factory=SingleCellFootprint)
    battery_level: FiniteFloat = Field(ge=0.0)
    battery_capacity: FiniteFloat = Field(default=100.0, gt=0.0)
    health: RobotHealthStatus = RobotHealthStatus.HEALTHY
    availability: RobotAvailability = RobotAvailability.IDLE
    current_task_id: TaskId | None = None
    current_path: Path = Field(default_factory=Path)
    state_version: StrictInt = Field(default=0, ge=0)
    updated_at_tick: SimulationTick = 0

    def occupied_cells(self) -> frozenset[GridCoord]:
        """Return the immutable grid cell set occupied at the current ``position``."""
        return self.footprint.occupied_cells(self.position)

    @model_validator(mode="after")
    def _validate_state_invariants(self) -> RobotState:
        if self.battery_level > self.battery_capacity:
            msg = "battery_level must not exceed battery_capacity."
            raise ValueError(msg)
        if self.availability is RobotAvailability.IDLE and self.current_task_id is not None:
            msg = "An IDLE robot snapshot must not hold an active current_task_id."
            raise ValueError(msg)
        return self

    def with_updates(
        self,
        *,
        position: GridCoord | _UnsetType = _UNSET,
        footprint: SingleCellFootprint | _UnsetType = _UNSET,
        battery_level: float | _UnsetType = _UNSET,
        battery_capacity: float | _UnsetType = _UNSET,
        health: RobotHealthStatus | _UnsetType = _UNSET,
        availability: RobotAvailability | _UnsetType = _UNSET,
        current_task_id: TaskId | _UnsetType | None = _UNSET,
        current_path: Path | _UnsetType = _UNSET,
        state_version: int | _UnsetType = _UNSET,
        updated_at_tick: int | _UnsetType = _UNSET,
    ) -> RobotState:
        """Return a new validated ``RobotState`` snapshot with updated fields."""
        payload: dict[str, object] = {
            "robot_id": self.robot_id,
            "position": self.position if position is _UNSET else position,
            "footprint": self.footprint if footprint is _UNSET else footprint,
            "battery_level": self.battery_level if battery_level is _UNSET else battery_level,
            "battery_capacity": (
                self.battery_capacity if battery_capacity is _UNSET else battery_capacity
            ),
            "health": self.health if health is _UNSET else health,
            "availability": self.availability if availability is _UNSET else availability,
            "current_task_id": (
                self.current_task_id if current_task_id is _UNSET else current_task_id
            ),
            "current_path": self.current_path if current_path is _UNSET else current_path,
            "state_version": self.state_version if state_version is _UNSET else state_version,
            "updated_at_tick": (
                self.updated_at_tick if updated_at_tick is _UNSET else updated_at_tick
            ),
        }
        return type(self).model_validate(payload)


class RobotLifecycleError(ValueError):
    """Raised when a robot availability/lifecycle transition violates domain rules."""


_STRICT_NONNEG_INT_ADAPTER: Final[TypeAdapter[int]] = TypeAdapter(SimulationTick)

ALLOWED_ROBOT_AVAILABILITY_TRANSITIONS: Final[
    Mapping[RobotAvailability, frozenset[RobotAvailability]]
] = MappingProxyType(
    {
        RobotAvailability.IDLE: frozenset(
            {
                RobotAvailability.ASSIGNED,
                RobotAvailability.CHARGING,
                RobotAvailability.FAILED,
                RobotAvailability.OFFLINE,
            }
        ),
        RobotAvailability.ASSIGNED: frozenset(
            {
                RobotAvailability.NAVIGATING,
                RobotAvailability.BLOCKED,
                RobotAvailability.IDLE,
                RobotAvailability.FAILED,
                RobotAvailability.OFFLINE,
            }
        ),
        RobotAvailability.NAVIGATING: frozenset(
            {
                RobotAvailability.BLOCKED,
                RobotAvailability.IDLE,
                RobotAvailability.ASSIGNED,
                RobotAvailability.CHARGING,
                RobotAvailability.FAILED,
                RobotAvailability.OFFLINE,
            }
        ),
        RobotAvailability.BLOCKED: frozenset(
            {
                RobotAvailability.NAVIGATING,
                RobotAvailability.ASSIGNED,
                RobotAvailability.IDLE,
                RobotAvailability.CHARGING,
                RobotAvailability.FAILED,
                RobotAvailability.OFFLINE,
            }
        ),
        RobotAvailability.CHARGING: frozenset(
            {
                RobotAvailability.IDLE,
                RobotAvailability.ASSIGNED,
                RobotAvailability.FAILED,
                RobotAvailability.OFFLINE,
            }
        ),
        RobotAvailability.FAILED: frozenset(
            {
                RobotAvailability.IDLE,
                RobotAvailability.OFFLINE,
            }
        ),
        RobotAvailability.OFFLINE: frozenset(
            {
                RobotAvailability.IDLE,
            }
        ),
    }
)


def is_robot_availability_transition_allowed(
    current_availability: RobotAvailability,
    target_availability: RobotAvailability,
) -> bool:
    """Return ``True`` when ``current_availability -> target_availability`` is permitted."""
    raw_current: object = cast(object, current_availability)
    raw_target: object = cast(object, target_availability)
    if not isinstance(raw_current, RobotAvailability) or not isinstance(
        raw_target, RobotAvailability
    ):
        return False
    return raw_target in ALLOWED_ROBOT_AVAILABILITY_TRANSITIONS.get(
        raw_current,
        frozenset(),
    )


def transition_robot_availability(
    current: RobotState,
    *,
    target_availability: RobotAvailability,
    at_tick: int,
    current_task_id: TaskId | _UnsetType | None = _UNSET,
    health: RobotHealthStatus | _UnsetType = _UNSET,
) -> RobotState:
    """Validate and apply an availability lifecycle transition without mutating ``current``.

    Reconstructs ``current`` through Pydantic validation before checking the transition
    graph, monotonic ``at_tick >= current.updated_at_tick``, and task-ownership release
    semantics, then increments ``state_version`` by ``+1``.
    """
    raw_current: object = cast(object, current)
    if not isinstance(raw_current, RobotState):
        msg = f"current must be a RobotState instance, got {type(current).__name__}."
        raise RobotLifecycleError(msg)

    try:
        validated_current = RobotState.model_validate(raw_current.model_dump())
    except ValidationError as exc:
        msg = f"Invalid RobotState supplied for lifecycle transition: {exc}"
        raise RobotLifecycleError(msg) from exc

    try:
        validated_tick = _STRICT_NONNEG_INT_ADAPTER.validate_python(at_tick)
    except ValidationError as exc:
        msg = f"Invalid transition tick '{at_tick}': {exc}"
        raise RobotLifecycleError(msg) from exc

    raw_target: object = cast(object, target_availability)
    if not isinstance(raw_target, RobotAvailability):
        msg = (
            f"target_availability must be a RobotAvailability enum member, got "
            f"{target_availability!r}."
        )
        raise RobotLifecycleError(msg)
    validated_target: RobotAvailability = raw_target

    if validated_tick < validated_current.updated_at_tick:
        msg = (
            f"Robot '{validated_current.robot_id}' transition tick {validated_tick} "
            f"cannot precede updated_at_tick={validated_current.updated_at_tick}."
        )
        raise RobotLifecycleError(msg)

    if not is_robot_availability_transition_allowed(
        validated_current.availability,
        validated_target,
    ):
        msg = (
            f"Robot '{validated_current.robot_id}' cannot transition availability from "
            f"'{validated_current.availability.value}' to '{validated_target.value}'."
        )
        raise RobotLifecycleError(msg)

    next_task_id: TaskId | None
    if validated_target is RobotAvailability.IDLE:
        if current_task_id is _UNSET:
            if validated_current.current_task_id is not None:
                msg = (
                    f"Robot '{validated_current.robot_id}' cannot transition to 'idle' while "
                    f"holding active task '{validated_current.current_task_id}'; pass "
                    "current_task_id=None explicitly."
                )
                raise RobotLifecycleError(msg)
            next_task_id = None
        elif current_task_id is not None:
            msg = (
                f"Robot '{validated_current.robot_id}' transitioning to 'idle' cannot retain "
                f"current_task_id='{current_task_id}'."
            )
            raise RobotLifecycleError(msg)
        else:
            next_task_id = None
    elif isinstance(current_task_id, _UnsetType):
        next_task_id = validated_current.current_task_id
    else:
        next_task_id = current_task_id

    next_health = validated_current.health if isinstance(health, _UnsetType) else health

    try:
        return validated_current.with_updates(
            health=next_health,
            availability=validated_target,
            current_task_id=next_task_id,
            state_version=validated_current.state_version + 1,
            updated_at_tick=validated_tick,
        )
    except ValidationError as exc:
        msg = f"Robot '{validated_current.robot_id}' transition failed validation: {exc}"
        raise RobotLifecycleError(msg) from exc
