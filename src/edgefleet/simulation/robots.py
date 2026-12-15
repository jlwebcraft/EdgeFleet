"""Robot runtime initialization and validated state-update helpers (Roadmap 2.6)."""

from __future__ import annotations

from collections.abc import Sequence
from collections.abc import Set as AbstractSet
from typing import Final

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from edgefleet.domain.geometry import GridCoord
from edgefleet.domain.identifiers import _UNSET, FiniteFloat, RobotId, TaskId, _UnsetType
from edgefleet.domain.navigation import Path
from edgefleet.domain.robot import (
    RobotAvailability,
    RobotDefinition,
    RobotHealthStatus,
    RobotLifecycleError,
    RobotState,
    transition_robot_availability,
)
from edgefleet.domain.timing import SimulationTick
from edgefleet.domain.warehouse import WarehouseMap
from edgefleet.scenarios import WarehouseScenario
from edgefleet.simulation.clock import ClockError, validate_strict_tick

_NON_NULLABLE_UPDATE_FIELDS: Final[tuple[str, ...]] = (
    "position",
    "battery_level",
    "battery_capacity",
    "health",
    "availability",
    "current_path",
    "updated_at_tick",
)


class RobotInitializationError(ValueError):
    """Raised when runtime robot state cannot be initialized deterministically."""


class RobotStateUpdateError(ValueError):
    """Raised when a runtime robot-state update violates domain or map constraints."""


class RobotStateUpdate(BaseModel):
    """Typed, immutable runtime update descriptor for a single robot snapshot.

    Fields omitted from construction preserve the robot's existing values.
    Passing ``current_task_id=None`` explicitly clears an active task reference;
    explicitly passing ``None`` for any non-nullable field is rejected.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    robot_id: RobotId
    position: GridCoord | None = None
    battery_level: FiniteFloat | None = Field(default=None, ge=0.0)
    battery_capacity: FiniteFloat | None = Field(default=None, gt=0.0)
    health: RobotHealthStatus | None = None
    availability: RobotAvailability | None = None
    current_task_id: TaskId | None = None
    current_path: Path | None = None
    updated_at_tick: SimulationTick | None = None

    @model_validator(mode="after")
    def _reject_explicit_nulls_on_required_fields(self) -> RobotStateUpdate:
        for field_name in _NON_NULLABLE_UPDATE_FIELDS:
            if field_name in self.model_fields_set and getattr(self, field_name) is None:
                msg = f"RobotStateUpdate field '{field_name}' cannot be explicitly set to None."
                raise ValueError(msg)
        return self


def initialize_robots(
    definitions: Sequence[RobotDefinition],
    *,
    warehouse_map: WarehouseMap,
    initial_tick: int = 0,
) -> tuple[RobotState, ...]:
    """Initialize a deterministic, validated fleet of ``RobotState`` snapshots.

    Validates every ``RobotDefinition`` against ``warehouse_map`` bounds, cell
    traversability, unique identifiers, and non-overlapping occupied spawn cells,
    returning snapshots ordered strictly by ascending ``RobotId``.
    """
    try:
        validated_tick = validate_strict_tick(initial_tick)
    except ClockError as exc:
        msg = f"Invalid initial_tick for robot initialization: {exc}"
        raise RobotInitializationError(msg) from exc

    seen_ids: set[RobotId] = set()
    occupied_spawn_cells: set[GridCoord] = set()
    initialized: list[RobotState] = []

    for index, raw_defn in enumerate(definitions):
        try:
            defn = RobotDefinition.model_validate(raw_defn.model_dump())
        except ValidationError as exc:
            msg = f"Invalid RobotDefinition at index {index}: {exc}"
            raise RobotInitializationError(msg) from exc

        if defn.robot_id in seen_ids:
            msg = f"Duplicate RobotId '{defn.robot_id}' during robot initialization."
            raise RobotInitializationError(msg)
        seen_ids.add(defn.robot_id)

        cells = defn.footprint.occupied_cells(defn.initial_position)
        for cell_coord in cells:
            if not warehouse_map.in_bounds(cell_coord):
                msg = (
                    f"Robot '{defn.robot_id}' spawn position {cell_coord.as_tuple()} "
                    f"is out of bounds for {warehouse_map.width}x{warehouse_map.height} map."
                )
                raise RobotInitializationError(msg)
            if not warehouse_map.is_traversable(cell_coord):
                msg = (
                    f"Robot '{defn.robot_id}' spawn position {cell_coord.as_tuple()} "
                    "occupies a non-traversable cell."
                )
                raise RobotInitializationError(msg)
            if cell_coord in occupied_spawn_cells:
                msg = (
                    f"Duplicate robot spawn cell {cell_coord.as_tuple()} "
                    f"for robot '{defn.robot_id}'."
                )
                raise RobotInitializationError(msg)
            occupied_spawn_cells.add(cell_coord)

        try:
            state = RobotState(
                robot_id=defn.robot_id,
                position=defn.initial_position,
                footprint=defn.footprint,
                battery_level=defn.initial_battery,
                battery_capacity=defn.battery_capacity,
                health=RobotHealthStatus.HEALTHY,
                availability=RobotAvailability.IDLE,
                current_task_id=None,
                current_path=Path(),
                state_version=0,
                updated_at_tick=validated_tick,
            )
        except ValidationError as exc:
            msg = f"Failed to construct initial RobotState for '{defn.robot_id}': {exc}"
            raise RobotInitializationError(msg) from exc

        initialized.append(state)

    initialized.sort(key=lambda state: state.robot_id)
    return tuple(initialized)


def initialize_robots_from_scenario(
    scenario: WarehouseScenario,
    *,
    initial_tick: int = 0,
) -> tuple[RobotState, ...]:
    """Deterministically initialize runtime ``RobotState``s from ``WarehouseScenario``."""
    try:
        validated_scenario = WarehouseScenario.model_validate(scenario.model_dump())
    except ValidationError as exc:
        msg = f"Invalid WarehouseScenario passed to robot initialization: {exc}"
        raise RobotInitializationError(msg) from exc

    return initialize_robots(
        validated_scenario.robots,
        warehouse_map=validated_scenario.warehouse_map,
        initial_tick=initial_tick,
    )


def build_updated_robot_state(
    current_state: RobotState,
    update: RobotStateUpdate,
    *,
    warehouse_map: WarehouseMap,
    known_task_ids: AbstractSet[TaskId],
    default_tick: int | None = None,
) -> RobotState:
    """Validate and construct a replacement ``RobotState`` without mutating ``current_state``.

    Validates map bounds/traversability for updated pose and path waypoints, checks
    ``current_task_id`` membership against ``known_task_ids``, enforces monotonic
    non-decreasing ticks, and delegates Pydantic field/cross-field checks to
    ``RobotState.with_updates(...)``.
    """
    if update.robot_id != current_state.robot_id:
        msg = f"Update targets robot '{update.robot_id}', expected '{current_state.robot_id}'."
        raise RobotStateUpdateError(msg)

    fields_set = update.model_fields_set

    new_position: GridCoord | _UnsetType = _UNSET
    if "position" in fields_set:
        if update.position is None:
            msg = "position cannot be None."
            raise RobotStateUpdateError(msg)
        for cell_coord in current_state.footprint.occupied_cells(update.position):
            if not warehouse_map.in_bounds(cell_coord):
                msg = (
                    f"Robot '{current_state.robot_id}' target position {cell_coord.as_tuple()} "
                    f"is out of bounds for {warehouse_map.width}x{warehouse_map.height} map."
                )
                raise RobotStateUpdateError(msg)
            if not warehouse_map.is_traversable(cell_coord):
                msg = (
                    f"Robot '{current_state.robot_id}' target position {cell_coord.as_tuple()} "
                    "is not traversable."
                )
                raise RobotStateUpdateError(msg)
        new_position = update.position

    new_path: Path | _UnsetType = _UNSET
    if "current_path" in fields_set:
        if update.current_path is None:
            msg = "current_path cannot be None; use Path() for an empty/unavailable path."
            raise RobotStateUpdateError(msg)
        for waypoint in update.current_path.waypoints:
            if not warehouse_map.in_bounds(waypoint):
                msg = (
                    f"Robot '{current_state.robot_id}' path waypoint {waypoint.as_tuple()} "
                    f"is out of bounds for {warehouse_map.width}x{warehouse_map.height} map."
                )
                raise RobotStateUpdateError(msg)
            if not warehouse_map.is_traversable(waypoint):
                msg = (
                    f"Robot '{current_state.robot_id}' path waypoint {waypoint.as_tuple()} "
                    "is not traversable."
                )
                raise RobotStateUpdateError(msg)
        new_path = update.current_path

    new_task_id: TaskId | _UnsetType | None = _UNSET
    if "current_task_id" in fields_set:
        if update.current_task_id is not None and update.current_task_id not in known_task_ids:
            msg = (
                f"Robot '{current_state.robot_id}' references unknown task "
                f"'{update.current_task_id}'."
            )
            raise RobotStateUpdateError(msg)
        new_task_id = update.current_task_id

    new_battery_level: float | _UnsetType = _UNSET
    if "battery_level" in fields_set:
        if update.battery_level is None:
            msg = "battery_level cannot be None."
            raise RobotStateUpdateError(msg)
        new_battery_level = update.battery_level

    new_battery_capacity: float | _UnsetType = _UNSET
    if "battery_capacity" in fields_set:
        if update.battery_capacity is None:
            msg = "battery_capacity cannot be None."
            raise RobotStateUpdateError(msg)
        new_battery_capacity = update.battery_capacity

    new_health: RobotHealthStatus | _UnsetType = _UNSET
    if "health" in fields_set:
        if update.health is None:
            msg = "health cannot be None."
            raise RobotStateUpdateError(msg)
        new_health = update.health

    new_availability: RobotAvailability | _UnsetType = _UNSET
    if "availability" in fields_set:
        if update.availability is None:
            msg = "availability cannot be None."
            raise RobotStateUpdateError(msg)
        new_availability = update.availability

    raw_tick: int
    if "updated_at_tick" in fields_set:
        if update.updated_at_tick is None:
            msg = "updated_at_tick cannot be None."
            raise RobotStateUpdateError(msg)
        raw_tick = update.updated_at_tick
    elif default_tick is not None:
        raw_tick = default_tick
    else:
        raw_tick = current_state.updated_at_tick

    try:
        validated_tick = validate_strict_tick(raw_tick)
    except ClockError as exc:
        msg = f"Invalid updated_at_tick for robot '{current_state.robot_id}': {exc}"
        raise RobotStateUpdateError(msg) from exc

    if validated_tick < current_state.updated_at_tick:
        msg = (
            f"Robot '{current_state.robot_id}' updated_at_tick={validated_tick} "
            f"cannot precede previous updated_at_tick={current_state.updated_at_tick}."
        )
        raise RobotStateUpdateError(msg)

    try:
        if (
            not isinstance(new_availability, _UnsetType)
            and new_availability != current_state.availability
        ):
            lifecycle_state = transition_robot_availability(
                current_state,
                target_availability=new_availability,
                at_tick=validated_tick,
                current_task_id=new_task_id,
                health=new_health,
            )
            return lifecycle_state.with_updates(
                position=new_position,
                battery_level=new_battery_level,
                battery_capacity=new_battery_capacity,
                current_path=new_path,
            )
        return current_state.with_updates(
            position=new_position,
            battery_level=new_battery_level,
            battery_capacity=new_battery_capacity,
            health=new_health,
            availability=new_availability,
            current_task_id=new_task_id,
            current_path=new_path,
            state_version=current_state.state_version + 1,
            updated_at_tick=validated_tick,
        )
    except (RobotLifecycleError, ValidationError) as exc:
        msg = f"Invalid RobotState update for '{current_state.robot_id}': {exc}"
        raise RobotStateUpdateError(msg) from exc
