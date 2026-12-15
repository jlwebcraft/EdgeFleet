"""Deterministic, agent-owned local perception and occupancy views (Roadmap 3.2)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from enum import StrEnum
from typing import Final, TypeVar

from pydantic import BaseModel, ConfigDict, Field, StrictInt, ValidationError, model_validator

from edgefleet.domain.geometry import GridCoord
from edgefleet.domain.identifiers import FiniteFloat, MapId, RobotId
from edgefleet.domain.robot import RobotAvailability, RobotHealthStatus
from edgefleet.domain.timing import SimulationTick
from edgefleet.domain.warehouse import (
    CellKind,
    StaticObstacle,
    Station,
    WarehouseMap,
)
from edgefleet.simulation.clock import ClockError, validate_strict_tick
from edgefleet.simulation.engine import WorldSnapshot

DEFAULT_PERCEPTION_RADIUS: Final[int] = 2

_ExpectedT = TypeVar("_ExpectedT")


class PerceptionError(ValueError):
    """Raised when perception settings or frozen world snapshot inputs are invalid."""


def _require_type(value: object, expected_type: type[_ExpectedT], *, label: str) -> _ExpectedT:
    if not isinstance(value, expected_type):
        msg = f"{label} must be a {expected_type.__name__} instance, got {type(value).__name__}."
        raise PerceptionError(msg)
    return value


def _require_mapping(value: object, *, label: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        msg = f"{label} must be a mapping, got {type(value).__name__}."
        raise PerceptionError(msg)
    return value


class PerceptionConfig(BaseModel):
    """Configurable local Manhattan-distance perception settings for one agent.

    ``radius`` is a logical simulator grid parameter (default ``2`` cells), not a
    physical hardware sensor model.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    radius: StrictInt = Field(default=DEFAULT_PERCEPTION_RADIUS, ge=0)


class CellOccupancyStatus(StrEnum):
    """Spatial occupancy state of an observed cell inside an agent's perception range."""

    FREE = "free"
    STATIC_OBSTACLE = "static_obstacle"
    OCCUPIED_BY_ROBOT = "occupied_by_robot"
    SELF = "self"


class PerceivedCell(BaseModel):
    """Immutable view of one perceived grid cell, static role, and occupancy."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    coord: GridCoord
    kind: CellKind
    is_traversable: bool
    station: Station | None = None
    static_obstacle: StaticObstacle | None = None
    occupancy: CellOccupancyStatus
    occupant_robot_id: RobotId | None = None

    @model_validator(mode="after")
    def _validate_cell_consistency(self) -> PerceivedCell:
        if self.is_traversable != (self.kind is CellKind.TRAVERSABLE):
            msg = (
                f"PerceivedCell at {self.coord.as_tuple()} has is_traversable="
                f"{self.is_traversable} contradicting kind={self.kind.value!r}."
            )
            raise ValueError(msg)

        if self.kind is CellKind.OBSTACLE:
            if self.static_obstacle is None or self.static_obstacle.position != self.coord:
                msg = (
                    f"Obstacle PerceivedCell at {self.coord.as_tuple()} must include matching "
                    "StaticObstacle metadata."
                )
                raise ValueError(msg)
            if self.station is not None:
                msg = f"Obstacle PerceivedCell at {self.coord.as_tuple()} cannot hold a station."
                raise ValueError(msg)
            if self.occupancy is not CellOccupancyStatus.STATIC_OBSTACLE:
                msg = (
                    f"Obstacle PerceivedCell at {self.coord.as_tuple()} must have "
                    "occupancy=CellOccupancyStatus.STATIC_OBSTACLE."
                )
                raise ValueError(msg)
            if self.occupant_robot_id is not None:
                msg = (
                    f"Obstacle PerceivedCell at {self.coord.as_tuple()} cannot hold an "
                    "occupant_robot_id."
                )
                raise ValueError(msg)
        else:
            if self.static_obstacle is not None:
                msg = (
                    f"Traversable PerceivedCell at {self.coord.as_tuple()} cannot carry a "
                    "static_obstacle."
                )
                raise ValueError(msg)
            if self.station is not None and self.station.position != self.coord:
                msg = (
                    f"Station '{self.station.station_id}' position "
                    f"{self.station.position.as_tuple()} does not match cell "
                    f"{self.coord.as_tuple()}."
                )
                raise ValueError(msg)
            if self.occupancy is CellOccupancyStatus.STATIC_OBSTACLE:
                msg = (
                    f"Traversable PerceivedCell at {self.coord.as_tuple()} cannot have "
                    "occupancy=CellOccupancyStatus.STATIC_OBSTACLE."
                )
                raise ValueError(msg)
            if self.occupancy is CellOccupancyStatus.FREE and self.occupant_robot_id is not None:
                msg = (
                    f"FREE PerceivedCell at {self.coord.as_tuple()} must not specify "
                    "occupant_robot_id."
                )
                raise ValueError(msg)
            if (
                self.occupancy in {CellOccupancyStatus.SELF, CellOccupancyStatus.OCCUPIED_BY_ROBOT}
                and self.occupant_robot_id is None
            ):
                msg = (
                    f"Occupied PerceivedCell at {self.coord.as_tuple()} requires occupant_robot_id."
                )
                raise ValueError(msg)
        return self


class PerceivedRobot(BaseModel):
    """Minimal immutable peer robot observation inside an agent's perception range."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    robot_id: RobotId
    position: GridCoord
    availability: RobotAvailability
    health: RobotHealthStatus
    battery_level: FiniteFloat = Field(ge=0.0)
    battery_capacity: FiniteFloat = Field(gt=0.0)
    state_version: StrictInt = Field(ge=0)
    updated_at_tick: SimulationTick

    @model_validator(mode="after")
    def _validate_battery_bounds(self) -> PerceivedRobot:
        if self.battery_level > self.battery_capacity:
            msg = "PerceivedRobot battery_level must not exceed battery_capacity."
            raise ValueError(msg)
        return self


class LocalPerception(BaseModel):
    """Immutable agent-scoped warehouse and occupancy view for one simulation tick."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    observer_id: RobotId
    observer_position: GridCoord
    sim_tick: SimulationTick
    map_id: MapId
    map_width: StrictInt = Field(ge=1)
    map_height: StrictInt = Field(ge=1)
    perception_radius: StrictInt = Field(ge=0)
    perceived_cells: tuple[PerceivedCell, ...]
    nearby_obstacles: tuple[StaticObstacle, ...] = ()
    nearby_robots: tuple[PerceivedRobot, ...] = ()

    @model_validator(mode="after")
    def _validate_local_perception_invariants(self) -> LocalPerception:
        if not (
            0 <= self.observer_position.x < self.map_width
            and 0 <= self.observer_position.y < self.map_height
        ):
            msg = (
                f"observer_position {self.observer_position.as_tuple()} is out of bounds for "
                f"{self.map_width}x{self.map_height} map."
            )
            raise ValueError(msg)

        cells_by_coord: dict[GridCoord, PerceivedCell] = {}
        obstacle_cells_by_coord: dict[GridCoord, StaticObstacle] = {}
        self_cells: list[PerceivedCell] = []
        occupied_robot_cells: dict[GridCoord, PerceivedCell] = {}
        for cell in self.perceived_cells:
            if not (0 <= cell.coord.x < self.map_width and 0 <= cell.coord.y < self.map_height):
                msg = (
                    f"PerceivedCell {cell.coord.as_tuple()} is out of bounds for "
                    f"{self.map_width}x{self.map_height} map."
                )
                raise ValueError(msg)
            if self.observer_position.manhattan_distance(cell.coord) > self.perception_radius:
                msg = (
                    f"PerceivedCell {cell.coord.as_tuple()} exceeds perception_radius="
                    f"{self.perception_radius}."
                )
                raise ValueError(msg)
            if cell.coord in cells_by_coord:
                msg = f"Duplicate PerceivedCell coordinate {cell.coord.as_tuple()}."
                raise ValueError(msg)
            cells_by_coord[cell.coord] = cell
            if cell.kind is CellKind.OBSTACLE:
                if cell.static_obstacle is None:
                    msg = (
                        f"Obstacle PerceivedCell at {cell.coord.as_tuple()} is missing "
                        "static_obstacle metadata."
                    )
                    raise ValueError(msg)
                obstacle_cells_by_coord[cell.coord] = cell.static_obstacle
            if cell.occupancy is CellOccupancyStatus.SELF:
                self_cells.append(cell)
            elif cell.occupancy is CellOccupancyStatus.OCCUPIED_BY_ROBOT:
                occupied_robot_cells[cell.coord] = cell

        if len(self_cells) != 1:
            msg = f"LocalPerception requires exactly one SELF cell, found {len(self_cells)}."
            raise ValueError(msg)
        self_cell = self_cells[0]
        if (
            self_cell.coord != self.observer_position
            or self_cell.occupant_robot_id != self.observer_id
        ):
            msg = (
                f"Observer SELF cell {self_cell.coord.as_tuple()} "
                f"(occupant={self_cell.occupant_robot_id!r}) must match "
                f"observer_position={self.observer_position.as_tuple()} and "
                f"observer_id={self.observer_id!r}."
            )
            raise ValueError(msg)

        nearby_obstacles_by_coord: dict[GridCoord, StaticObstacle] = {}
        seen_obstacle_ids: set[object] = set()
        for obs in self.nearby_obstacles:
            if obs.obstacle_id in seen_obstacle_ids:
                msg = f"Duplicate nearby obstacle ID '{obs.obstacle_id}'."
                raise ValueError(msg)
            seen_obstacle_ids.add(obs.obstacle_id)
            if obs.position in nearby_obstacles_by_coord:
                msg = f"Duplicate nearby obstacle coordinate {obs.position.as_tuple()}."
                raise ValueError(msg)
            nearby_obstacles_by_coord[obs.position] = obs

        if set(nearby_obstacles_by_coord.keys()) != set(obstacle_cells_by_coord.keys()):
            msg = "nearby_obstacles must match perceived obstacle cells 1:1."
            raise ValueError(msg)
        for coord, obs in nearby_obstacles_by_coord.items():
            if obs != obstacle_cells_by_coord[coord]:
                msg = (
                    f"Nearby obstacle at {coord.as_tuple()} ({obs.obstacle_id}) contradicts "
                    f"perceived obstacle cell ({obstacle_cells_by_coord[coord].obstacle_id})."
                )
                raise ValueError(msg)

        seen_robot_ids: set[RobotId] = set()
        nearby_robots_by_coord: dict[GridCoord, PerceivedRobot] = {}
        for robot in self.nearby_robots:
            if robot.robot_id == self.observer_id:
                msg = f"nearby_robots must exclude observer '{self.observer_id}'."
                raise ValueError(msg)
            if robot.robot_id in seen_robot_ids:
                msg = f"Duplicate nearby robot '{robot.robot_id}' in LocalPerception."
                raise ValueError(msg)
            seen_robot_ids.add(robot.robot_id)
            if self.observer_position.manhattan_distance(robot.position) > self.perception_radius:
                msg = (
                    f"Nearby robot '{robot.robot_id}' at {robot.position.as_tuple()} exceeds "
                    f"perception_radius={self.perception_radius}."
                )
                raise ValueError(msg)
            if robot.position == self.observer_position:
                msg = (
                    f"Nearby robot '{robot.robot_id}' cannot occupy observer_position "
                    f"{self.observer_position.as_tuple()}."
                )
                raise ValueError(msg)
            if robot.position in nearby_robots_by_coord:
                msg = (
                    f"Duplicate nearby robot position {robot.position.as_tuple()} for "
                    f"'{nearby_robots_by_coord[robot.position].robot_id}' and '{robot.robot_id}'."
                )
                raise ValueError(msg)
            nearby_robots_by_coord[robot.position] = robot

        if set(occupied_robot_cells.keys()) != set(nearby_robots_by_coord.keys()):
            msg = "OCCUPIED_BY_ROBOT cells must correspond 1:1 with nearby_robots."
            raise ValueError(msg)
        for coord, robot_cell in occupied_robot_cells.items():
            expected_robot = nearby_robots_by_coord[coord]
            if robot_cell.occupant_robot_id != expected_robot.robot_id:
                msg = (
                    f"OCCUPIED_BY_ROBOT cell at {coord.as_tuple()} claims occupant "
                    f"'{robot_cell.occupant_robot_id}', contradicting nearby_robots entry "
                    f"'{expected_robot.robot_id}'."
                )
                raise ValueError(msg)

        ordered_cells = tuple(sorted(self.perceived_cells, key=lambda c: (c.coord.y, c.coord.x)))
        ordered_obstacles = tuple(
            sorted(
                self.nearby_obstacles,
                key=lambda obs: (obs.position.y, obs.position.x, obs.obstacle_id.root),
            )
        )
        ordered_robots = tuple(sorted(self.nearby_robots, key=lambda r: r.robot_id))
        object.__setattr__(self, "perceived_cells", ordered_cells)
        object.__setattr__(self, "nearby_obstacles", ordered_obstacles)
        object.__setattr__(self, "nearby_robots", ordered_robots)
        return self

    def is_observed(self, coord: GridCoord) -> bool:
        """Return whether ``coord`` falls inside this local perception window."""
        return self.cell_at(coord) is not None

    def cell_at(self, coord: GridCoord) -> PerceivedCell | None:
        """Return the ``PerceivedCell`` at ``coord``, or ``None`` if unobserved."""
        for cell in self.perceived_cells:
            if cell.coord == coord:
                return cell
        return None

    def is_known_traversable(self, coord: GridCoord) -> bool:
        """Return ``True`` only when ``coord`` is observed and statically traversable."""
        cell = self.cell_at(coord)
        return cell is not None and cell.is_traversable

    def occupancy_at(self, coord: GridCoord) -> CellOccupancyStatus | None:
        """Return the perceived occupancy status at ``coord``, or ``None`` if unobserved."""
        cell = self.cell_at(coord)
        return cell.occupancy if cell is not None else None

    def occupied_cells(self) -> tuple[GridCoord, ...]:
        """Return observed coordinates currently occupied by obstacles or robots."""
        return tuple(
            cell.coord
            for cell in self.perceived_cells
            if cell.occupancy is not CellOccupancyStatus.FREE
        )

    def free_cells(self) -> tuple[GridCoord, ...]:
        """Return observed traversable coordinates with no robot or obstacle."""
        return tuple(
            cell.coord
            for cell in self.perceived_cells
            if cell.occupancy is CellOccupancyStatus.FREE
        )


def _extract_warehouse_map(raw_state: Mapping[str, object]) -> WarehouseMap:
    if "warehouse_map" not in raw_state:
        msg = "WorldSnapshot state is missing required 'warehouse_map' data for perception."
        raise PerceptionError(msg)

    raw_map = _require_mapping(raw_state["warehouse_map"], label="WorldSnapshot['warehouse_map']")

    required_keys = (
        "map_id",
        "width",
        "height",
        "cells",
        "static_obstacles",
        "pickup_stations",
        "drop_off_stations",
    )
    for key in required_keys:
        if key not in raw_map:
            msg = f"Serialized warehouse_map is missing required key '{key}'."
            raise PerceptionError(msg)

    # Check consistency with top-level summary metadata when present.
    for summary_key in ("map_id", "width", "height"):
        if summary_key in raw_state and raw_state[summary_key] != raw_map[summary_key]:
            msg = (
                f"Contradictory WorldSnapshot metadata for '{summary_key}': "
                f"{raw_state[summary_key]!r} != {raw_map[summary_key]!r}."
            )
            raise PerceptionError(msg)

    raw_cells = raw_map["cells"]
    if isinstance(raw_cells, (str, bytes)) or not isinstance(raw_cells, Sequence):
        msg = "Serialized warehouse_map['cells'] must be a sequence."
        raise PerceptionError(msg)

    parsed_cells: list[dict[str, object]] = []
    for index, raw_cell in enumerate(raw_cells):
        cell_map = _require_mapping(raw_cell, label=f"warehouse_map['cells'][{index}]")
        if "x" not in cell_map or "y" not in cell_map or "kind" not in cell_map:
            msg = f"Cell entry at index {index} must define 'x', 'y', and 'kind'."
            raise PerceptionError(msg)
        parsed_cells.append(
            {
                "coord": {"x": cell_map["x"], "y": cell_map["y"]},
                "kind": cell_map["kind"],
            }
        )

    try:
        return WarehouseMap.model_validate(
            {
                "map_id": raw_map["map_id"],
                "width": raw_map["width"],
                "height": raw_map["height"],
                "cells": parsed_cells,
                "static_obstacles": raw_map["static_obstacles"],
                "pickup_stations": raw_map["pickup_stations"],
                "drop_off_stations": raw_map["drop_off_stations"],
            }
        )
    except ValidationError as exc:
        msg = f"Invalid warehouse_map payload in WorldSnapshot: {exc}"
        raise PerceptionError(msg) from exc


def _extract_robots(
    raw_state: Mapping[str, object],
    *,
    warehouse_map: WarehouseMap,
) -> dict[RobotId, PerceivedRobot]:
    if "robots" not in raw_state:
        msg = "WorldSnapshot state is missing required 'robots' data for perception."
        raise PerceptionError(msg)

    raw_robots = raw_state["robots"]
    if isinstance(raw_robots, (str, bytes)) or not isinstance(raw_robots, Sequence):
        msg = "WorldSnapshot['robots'] must be a sequence."
        raise PerceptionError(msg)

    robots_by_id: dict[RobotId, PerceivedRobot] = {}
    occupied_by_position: dict[GridCoord, RobotId] = {}

    for index, entry in enumerate(raw_robots):
        robot_map = _require_mapping(entry, label=f"WorldSnapshot['robots'][{index}]")
        payload = {
            "robot_id": robot_map.get("robot_id"),
            "position": robot_map.get("position"),
            "availability": robot_map.get("availability"),
            "health": robot_map.get("health"),
            "battery_level": robot_map.get("battery_level"),
            "battery_capacity": robot_map.get("battery_capacity"),
            "state_version": robot_map.get("state_version"),
            "updated_at_tick": robot_map.get("updated_at_tick"),
        }
        try:
            perceived_robot = PerceivedRobot.model_validate(payload)
        except ValidationError as exc:
            msg = f"Invalid robot record at WorldSnapshot['robots'][{index}]: {exc}"
            raise PerceptionError(msg) from exc

        if perceived_robot.robot_id in robots_by_id:
            msg = f"Duplicate RobotId '{perceived_robot.robot_id}' in WorldSnapshot['robots']."
            raise PerceptionError(msg)
        if not warehouse_map.in_bounds(perceived_robot.position):
            msg = (
                f"Robot '{perceived_robot.robot_id}' position "
                f"{perceived_robot.position.as_tuple()} is out of bounds for "
                f"{warehouse_map.width}x{warehouse_map.height} map."
            )
            raise PerceptionError(msg)
        if not warehouse_map.is_traversable(perceived_robot.position):
            msg = (
                f"Contradictory occupancy: robot '{perceived_robot.robot_id}' occupies "
                f"static obstacle cell {perceived_robot.position.as_tuple()}."
            )
            raise PerceptionError(msg)

        existing_occupant = occupied_by_position.get(perceived_robot.position)
        if existing_occupant is not None:
            msg = (
                f"Contradictory occupancy at {perceived_robot.position.as_tuple()}: "
                f"robots '{existing_occupant}' and '{perceived_robot.robot_id}' "
                "occupy the same cell."
            )
            raise PerceptionError(msg)

        robots_by_id[perceived_robot.robot_id] = perceived_robot
        occupied_by_position[perceived_robot.position] = perceived_robot.robot_id

    return robots_by_id


def build_local_perception(
    *,
    observer_id: RobotId,
    observer_position: GridCoord,
    snapshot: WorldSnapshot,
    config: PerceptionConfig | None = None,
) -> LocalPerception:
    """Construct an immutable, canonically ordered ``LocalPerception`` from ``WorldSnapshot``."""
    validated_observer_id = _require_type(observer_id, RobotId, label="observer_id")
    validated_position = _require_type(observer_position, GridCoord, label="observer_position")
    validated_snapshot = _require_type(snapshot, WorldSnapshot, label="snapshot")

    if config is None:
        validated_config = PerceptionConfig()
    else:
        raw_cfg = _require_type(config, PerceptionConfig, label="config")
        try:
            validated_config = PerceptionConfig.model_validate(raw_cfg.model_dump())
        except ValidationError as exc:
            msg = f"Invalid PerceptionConfig: {exc}"
            raise PerceptionError(msg) from exc

    try:
        sim_tick = validate_strict_tick(validated_snapshot.sim_tick)
    except ClockError as exc:
        msg = f"Invalid WorldSnapshot sim_tick for perception: {exc}"
        raise PerceptionError(msg) from exc

    raw_state = _require_mapping(validated_snapshot.state, label="WorldSnapshot.state")
    if "sim_tick" in raw_state:
        serialized_tick = raw_state["sim_tick"]
        if isinstance(serialized_tick, bool) or not isinstance(serialized_tick, int):
            msg = (
                "WorldSnapshot.state['sim_tick'] must be a strict integer, "
                f"got {type(serialized_tick).__name__}."
            )
            raise PerceptionError(msg)
        if serialized_tick != sim_tick:
            msg = (
                f"WorldSnapshot tick mismatch: envelope sim_tick={sim_tick} != "
                f"state sim_tick={serialized_tick}."
            )
            raise PerceptionError(msg)

    warehouse_map = _extract_warehouse_map(raw_state)
    if not warehouse_map.in_bounds(validated_position):
        msg = (
            f"Observer '{validated_observer_id}' position {validated_position.as_tuple()} "
            f"is out of bounds for {warehouse_map.width}x{warehouse_map.height} map."
        )
        raise PerceptionError(msg)
    if not warehouse_map.is_traversable(validated_position):
        msg = (
            f"Contradictory occupancy: observer '{validated_observer_id}' position "
            f"{validated_position.as_tuple()} is a static obstacle cell."
        )
        raise PerceptionError(msg)

    robots_by_id = _extract_robots(raw_state, warehouse_map=warehouse_map)
    recorded_self = robots_by_id.get(validated_observer_id)
    if recorded_self is None:
        msg = (
            f"Observer '{validated_observer_id}' is missing from authoritative "
            "WorldSnapshot['robots']."
        )
        raise PerceptionError(msg)
    if recorded_self.position != validated_position:
        msg = (
            f"Observer '{validated_observer_id}' local position {validated_position.as_tuple()} "
            f"contradicts WorldSnapshot position {recorded_self.position.as_tuple()}."
        )
        raise PerceptionError(msg)

    robots_by_coord: dict[GridCoord, PerceivedRobot] = {
        robot.position: robot for robot in robots_by_id.values()
    }
    occupant_at_self = robots_by_coord.get(validated_position)
    if occupant_at_self is not None and occupant_at_self.robot_id != validated_observer_id:
        msg = (
            f"Contradictory occupancy at observer cell {validated_position.as_tuple()}: "
            f"'{validated_observer_id}' collides with '{occupant_at_self.robot_id}'."
        )
        raise PerceptionError(msg)

    obstacles_by_coord: dict[GridCoord, StaticObstacle] = {
        obs.position: obs for obs in warehouse_map.static_obstacles
    }
    stations_by_coord: dict[GridCoord, Station] = {
        st.position: st for st in (*warehouse_map.pickup_stations, *warehouse_map.drop_off_stations)
    }

    radius = validated_config.radius
    perceived_cells: list[PerceivedCell] = []
    nearby_obstacles: list[StaticObstacle] = []
    nearby_robots: list[PerceivedRobot] = []

    for cell in warehouse_map.cells:
        if validated_position.manhattan_distance(cell.coord) > radius:
            continue
        static_obstacle = obstacles_by_coord.get(cell.coord)
        station = stations_by_coord.get(cell.coord)
        other_or_self = robots_by_coord.get(cell.coord)

        if cell.kind is CellKind.OBSTACLE:
            if static_obstacle is None:
                msg = f"Missing StaticObstacle metadata at obstacle cell {cell.coord.as_tuple()}."
                raise PerceptionError(msg)
            occupancy = CellOccupancyStatus.STATIC_OBSTACLE
            occupant_id: RobotId | None = None
            nearby_obstacles.append(static_obstacle)
        elif cell.coord == validated_position:
            occupancy = CellOccupancyStatus.SELF
            occupant_id = validated_observer_id
        elif other_or_self is not None:
            occupancy = CellOccupancyStatus.OCCUPIED_BY_ROBOT
            occupant_id = other_or_self.robot_id
            nearby_robots.append(other_or_self)
        else:
            occupancy = CellOccupancyStatus.FREE
            occupant_id = None

        perceived_cells.append(
            PerceivedCell(
                coord=cell.coord,
                kind=cell.kind,
                is_traversable=cell.is_traversable,
                station=station,
                static_obstacle=static_obstacle,
                occupancy=occupancy,
                occupant_robot_id=occupant_id,
            )
        )

    # Confirm no nearby peer robot was skipped by cell scan.
    nearby_obstacles_sorted = tuple(
        sorted(
            nearby_obstacles,
            key=lambda obs: (obs.position.y, obs.position.x, obs.obstacle_id.root),
        )
    )
    nearby_robots_sorted = tuple(sorted(nearby_robots, key=lambda r: r.robot_id))

    try:
        return LocalPerception(
            observer_id=validated_observer_id,
            observer_position=validated_position,
            sim_tick=sim_tick,
            map_id=warehouse_map.map_id,
            map_width=warehouse_map.width,
            map_height=warehouse_map.height,
            perception_radius=radius,
            perceived_cells=tuple(perceived_cells),
            nearby_obstacles=nearby_obstacles_sorted,
            nearby_robots=nearby_robots_sorted,
        )
    except ValidationError as exc:
        msg = f"Failed to construct validated LocalPerception: {exc}"
        raise PerceptionError(msg) from exc
