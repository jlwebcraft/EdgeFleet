"""Warehouse map, cell, obstacle, and station domain definitions (ADR-002, ADR-003)."""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, StrictInt, model_validator

from edgefleet.domain.geometry import GridCoord
from edgefleet.domain.identifiers import (
    MapId,
    ObstacleId,
    StationId,
    normalize_optional_label,
)
from edgefleet.domain.timing import PositiveSimulationTick, SimulationTick

OptionalLabel = Annotated[str | None, BeforeValidator(normalize_optional_label)]


class CellKind(StrEnum):
    """Canonical spatial classification of a static warehouse grid cell."""

    TRAVERSABLE = "traversable"
    OBSTACLE = "obstacle"


class Cell(BaseModel):
    """Immutable warehouse grid cell.

    Traversability is derived solely from ``kind`` so a cell can never hold
    contradictory traversability flags.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    coord: GridCoord
    kind: CellKind = CellKind.TRAVERSABLE

    @property
    def is_traversable(self) -> bool:
        """Return whether robots may occupy or traverse this static cell."""
        return self.kind is CellKind.TRAVERSABLE


class ObstacleKind(StrEnum):
    """Classification distinguishing static layout obstacles from dynamic obstructions."""

    STATIC = "static"
    DYNAMIC = "dynamic"


class StaticObstacle(BaseModel):
    """Immutable static obstacle occupying one grid cell (ADR-003 single-cell model)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    obstacle_id: ObstacleId
    position: GridCoord
    kind: Literal[ObstacleKind.STATIC] = ObstacleKind.STATIC
    label: OptionalLabel = None


class DynamicObstacle(BaseModel):
    """Immutable snapshot of a dynamic obstruction with logical tick lifecycle bounds."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    obstacle_id: ObstacleId
    position: GridCoord
    kind: Literal[ObstacleKind.DYNAMIC] = ObstacleKind.DYNAMIC
    active: bool = True
    activated_at_tick: SimulationTick = 0
    expires_at_tick: PositiveSimulationTick | None = None
    label: OptionalLabel = None

    @model_validator(mode="after")
    def _validate_tick_bounds(self) -> DynamicObstacle:
        if self.expires_at_tick is not None and self.expires_at_tick <= self.activated_at_tick:
            msg = "DynamicObstacle expires_at_tick must be strictly greater than activated_at_tick."
            raise ValueError(msg)
        return self


class StationType(StrEnum):
    """Role of a warehouse station cell."""

    PICKUP = "pickup"
    DROPOFF = "dropoff"


class Station(BaseModel):
    """Immutable warehouse pickup or drop-off station located on a traversable cell."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    station_id: StationId
    position: GridCoord
    station_type: StationType
    label: OptionalLabel = None


class WarehouseMap(BaseModel):
    """Immutable warehouse layout definition enforcing bounds and spatial consistency.

    Cells are stored canonically in row-major ``(y, x)`` order matching ADR-002's
    internal ``grid[y][x]`` indexing convention.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    map_id: MapId
    width: StrictInt = Field(ge=1)
    height: StrictInt = Field(ge=1)
    cells: tuple[Cell, ...]
    static_obstacles: tuple[StaticObstacle, ...] = ()
    pickup_stations: tuple[Station, ...] = ()
    drop_off_stations: tuple[Station, ...] = ()

    @model_validator(mode="after")
    def _validate_map_consistency(self) -> WarehouseMap:
        expected_cell_count = self.width * self.height
        seen_coords: set[GridCoord] = set()
        obstacle_coords_from_cells: set[GridCoord] = set()

        for cell in self.cells:
            if not (0 <= cell.coord.x < self.width and 0 <= cell.coord.y < self.height):
                msg = (
                    f"Cell coordinate {cell.coord.as_tuple()} is out of bounds "
                    f"for {self.width}x{self.height} map."
                )
                raise ValueError(msg)
            if cell.coord in seen_coords:
                msg = f"Duplicate cell coordinate {cell.coord.as_tuple()} in WarehouseMap."
                raise ValueError(msg)
            seen_coords.add(cell.coord)
            if cell.kind is CellKind.OBSTACLE:
                obstacle_coords_from_cells.add(cell.coord)

        if len(seen_coords) != expected_cell_count:
            msg = (
                f"WarehouseMap requires complete grid coverage of {expected_cell_count} cells, "
                f"got {len(seen_coords)}."
            )
            raise ValueError(msg)

        seen_obstacle_ids: set[ObstacleId] = set()
        obstacle_coords_from_entities: set[GridCoord] = set()
        for obstacle in self.static_obstacles:
            if obstacle.obstacle_id in seen_obstacle_ids:
                msg = f"Duplicate ObstacleId '{obstacle.obstacle_id}' in WarehouseMap."
                raise ValueError(msg)
            seen_obstacle_ids.add(obstacle.obstacle_id)
            if not (
                0 <= obstacle.position.x < self.width and 0 <= obstacle.position.y < self.height
            ):
                msg = (
                    f"StaticObstacle '{obstacle.obstacle_id}' at {obstacle.position.as_tuple()} "
                    f"is out of bounds for {self.width}x{self.height} map."
                )
                raise ValueError(msg)
            if obstacle.position in obstacle_coords_from_entities:
                msg = (
                    f"Duplicate static obstacle position {obstacle.position.as_tuple()} "
                    "in WarehouseMap."
                )
                raise ValueError(msg)
            obstacle_coords_from_entities.add(obstacle.position)

        if obstacle_coords_from_entities != obstacle_coords_from_cells:
            msg = (
                "StaticObstacle positions must match CellKind.OBSTACLE cells 1:1 "
                "to prevent contradictory traversability."
            )
            raise ValueError(msg)

        seen_station_ids: set[StationId] = set()
        seen_station_coords: set[GridCoord] = set()

        for station in self.pickup_stations:
            if station.station_type is not StationType.PICKUP:
                msg = (
                    f"Station '{station.station_id}' in pickup_stations must have "
                    f"station_type={StationType.PICKUP.value!r}."
                )
                raise ValueError(msg)
            self._validate_station_entry(
                station=station,
                obstacle_coords=obstacle_coords_from_cells,
                seen_station_ids=seen_station_ids,
                seen_station_coords=seen_station_coords,
            )

        for station in self.drop_off_stations:
            if station.station_type is not StationType.DROPOFF:
                msg = (
                    f"Station '{station.station_id}' in drop_off_stations must have "
                    f"station_type={StationType.DROPOFF.value!r}."
                )
                raise ValueError(msg)
            self._validate_station_entry(
                station=station,
                obstacle_coords=obstacle_coords_from_cells,
                seen_station_ids=seen_station_ids,
                seen_station_coords=seen_station_coords,
            )

        ordered_cells = tuple(sorted(self.cells, key=lambda c: (c.coord.y, c.coord.x)))
        object.__setattr__(self, "cells", ordered_cells)
        return self

    def _validate_station_entry(
        self,
        *,
        station: Station,
        obstacle_coords: set[GridCoord],
        seen_station_ids: set[StationId],
        seen_station_coords: set[GridCoord],
    ) -> None:
        if station.station_id in seen_station_ids:
            msg = f"Duplicate StationId '{station.station_id}' in WarehouseMap."
            raise ValueError(msg)
        seen_station_ids.add(station.station_id)
        if not (0 <= station.position.x < self.width and 0 <= station.position.y < self.height):
            msg = (
                f"Station '{station.station_id}' at {station.position.as_tuple()} "
                f"is out of bounds for {self.width}x{self.height} map."
            )
            raise ValueError(msg)
        if station.position in obstacle_coords:
            msg = (
                f"Station '{station.station_id}' at {station.position.as_tuple()} "
                "cannot occupy an obstacle cell."
            )
            raise ValueError(msg)
        if station.position in seen_station_coords:
            msg = f"Duplicate station position {station.position.as_tuple()} in WarehouseMap."
            raise ValueError(msg)
        seen_station_coords.add(station.position)

    def in_bounds(self, coord: GridCoord) -> bool:
        """Return whether ``coord`` falls inside ``[0, width) x [0, height)``."""
        return 0 <= coord.x < self.width and 0 <= coord.y < self.height

    def cell_at(self, coord: GridCoord) -> Cell:
        """Return the ``Cell`` at ``coord`` using row-major ``grid[y][x]`` indexing."""
        if not self.in_bounds(coord):
            msg = (
                f"Coordinate {coord.as_tuple()} is out of bounds "
                f"for {self.width}x{self.height} map."
            )
            raise ValueError(msg)
        row, col = coord.to_row_col()
        return self.cells[row * self.width + col]

    def is_traversable(self, coord: GridCoord) -> bool:
        """Return whether ``coord`` is inside bounds and statically traversable."""
        return self.in_bounds(coord) and self.cell_at(coord).is_traversable
