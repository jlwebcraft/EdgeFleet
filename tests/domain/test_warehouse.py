"""Unit tests for WarehouseMap, Cell, obstacles, and Station domain models."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from edgefleet.domain.geometry import GridCoord
from edgefleet.domain.identifiers import MapId, ObstacleId, StationId
from edgefleet.domain.warehouse import (
    Cell,
    CellKind,
    DynamicObstacle,
    ObstacleKind,
    StaticObstacle,
    Station,
    StationType,
    WarehouseMap,
)


def _build_grid_cells(
    width: int,
    height: int,
    obstacle_coords: set[GridCoord] | None = None,
) -> list[Cell]:
    blocked = obstacle_coords or set()
    return [
        Cell(
            coord=GridCoord(x=x, y=y),
            kind=CellKind.OBSTACLE if GridCoord(x=x, y=y) in blocked else CellKind.TRAVERSABLE,
        )
        for x in range(width)
        for y in range(height)
    ]


def test_valid_warehouse_map_and_row_major_indexing() -> None:
    obs_coord = GridCoord(x=1, y=1)
    pickup_coord = GridCoord(x=0, y=0)
    dropoff_coord = GridCoord(x=2, y=1)

    warehouse = WarehouseMap(
        map_id=MapId("wh-01"),
        width=3,
        height=2,
        cells=tuple(_build_grid_cells(3, 2, {obs_coord})),
        static_obstacles=(
            StaticObstacle(obstacle_id=ObstacleId("obs-1"), position=obs_coord, label="pillar"),
        ),
        pickup_stations=(
            Station(
                station_id=StationId("p-1"),
                position=pickup_coord,
                station_type=StationType.PICKUP,
            ),
        ),
        drop_off_stations=(
            Station(
                station_id=StationId("d-1"),
                position=dropoff_coord,
                station_type=StationType.DROPOFF,
            ),
        ),
    )

    assert warehouse.in_bounds(GridCoord(x=2, y=1)) is True
    assert warehouse.in_bounds(GridCoord(x=3, y=0)) is False
    assert warehouse.is_traversable(pickup_coord) is True
    assert warehouse.is_traversable(obs_coord) is False
    assert warehouse.cell_at(obs_coord).kind is CellKind.OBSTACLE
    assert warehouse.cells[0].coord == GridCoord(x=0, y=0)
    assert warehouse.cells[1].coord == GridCoord(x=1, y=0)

    round_trip = WarehouseMap.model_validate_json(warehouse.model_dump_json())
    assert round_trip == warehouse


@pytest.mark.parametrize(("width", "height"), [(0, 2), (2, 0), (-1, 3)])
def test_invalid_dimensions_rejected(width: int, height: int) -> None:
    with pytest.raises(ValidationError):
        WarehouseMap(map_id=MapId("wh-bad"), width=width, height=height, cells=())


def test_out_of_bounds_and_incomplete_cells_rejected() -> None:
    with pytest.raises(ValidationError):
        WarehouseMap(
            map_id=MapId("wh-incomplete"),
            width=2,
            height=2,
            cells=(Cell(coord=GridCoord(x=0, y=0)),),
        )

    bad_cells = (
        Cell(coord=GridCoord(x=0, y=0)),
        Cell(coord=GridCoord(x=1, y=0)),
        Cell(coord=GridCoord(x=0, y=1)),
        Cell(coord=GridCoord(x=2, y=1)),
    )
    with pytest.raises(ValidationError):
        WarehouseMap(map_id=MapId("wh-oob"), width=2, height=2, cells=bad_cells)


def test_duplicate_coordinates_and_duplicate_ids_rejected() -> None:
    dup_cells = (
        Cell(coord=GridCoord(x=0, y=0)),
        Cell(coord=GridCoord(x=0, y=0)),
        Cell(coord=GridCoord(x=1, y=0)),
        Cell(coord=GridCoord(x=1, y=1)),
    )
    with pytest.raises(ValidationError):
        WarehouseMap(map_id=MapId("wh-dup"), width=2, height=2, cells=dup_cells)

    obs_a = GridCoord(x=0, y=1)
    obs_b = GridCoord(x=1, y=1)
    with pytest.raises(ValidationError):
        WarehouseMap(
            map_id=MapId("wh-dup-obs-id"),
            width=2,
            height=2,
            cells=tuple(_build_grid_cells(2, 2, {obs_a, obs_b})),
            static_obstacles=(
                StaticObstacle(obstacle_id=ObstacleId("obs-1"), position=obs_a),
                StaticObstacle(obstacle_id=ObstacleId("obs-1"), position=obs_b),
            ),
        )

    with pytest.raises(ValidationError):
        WarehouseMap(
            map_id=MapId("wh-dup-station-id"),
            width=2,
            height=2,
            cells=tuple(_build_grid_cells(2, 2)),
            pickup_stations=(
                Station(
                    station_id=StationId("st-1"),
                    position=GridCoord(x=0, y=0),
                    station_type=StationType.PICKUP,
                ),
            ),
            drop_off_stations=(
                Station(
                    station_id=StationId("st-1"),
                    position=GridCoord(x=1, y=1),
                    station_type=StationType.DROPOFF,
                ),
            ),
        )


def test_station_obstacle_and_traversability_contradictions_rejected() -> None:
    obs_coord = GridCoord(x=1, y=0)

    # Cell marks obstacle, but no StaticObstacle entity matches it.
    with pytest.raises(ValidationError):
        WarehouseMap(
            map_id=MapId("wh-missing-obs"),
            width=2,
            height=2,
            cells=tuple(_build_grid_cells(2, 2, {obs_coord})),
        )

    # StaticObstacle points to a traversable cell.
    with pytest.raises(ValidationError):
        WarehouseMap(
            map_id=MapId("wh-contradict-obs"),
            width=2,
            height=2,
            cells=tuple(_build_grid_cells(2, 2)),
            static_obstacles=(StaticObstacle(obstacle_id=ObstacleId("obs-1"), position=obs_coord),),
        )

    # Station attempts to occupy an obstacle cell.
    with pytest.raises(ValidationError):
        WarehouseMap(
            map_id=MapId("wh-station-on-obs"),
            width=2,
            height=2,
            cells=tuple(_build_grid_cells(2, 2, {obs_coord})),
            static_obstacles=(StaticObstacle(obstacle_id=ObstacleId("obs-1"), position=obs_coord),),
            pickup_stations=(
                Station(
                    station_id=StationId("p-1"),
                    position=obs_coord,
                    station_type=StationType.PICKUP,
                ),
            ),
        )

    # Wrong station type inside drop_off_stations.
    with pytest.raises(ValidationError):
        WarehouseMap(
            map_id=MapId("wh-wrong-station-type"),
            width=2,
            height=2,
            cells=tuple(_build_grid_cells(2, 2)),
            drop_off_stations=(
                Station(
                    station_id=StationId("p-wrong"),
                    position=GridCoord(x=0, y=0),
                    station_type=StationType.PICKUP,
                ),
            ),
        )


def test_dynamic_obstacle_lifecycle_bounds() -> None:
    dyn = DynamicObstacle(
        obstacle_id=ObstacleId("dyn-1"),
        position=GridCoord(x=1, y=2),
        active=True,
        activated_at_tick=3,
        expires_at_tick=8,
    )
    assert dyn.kind is ObstacleKind.DYNAMIC

    with pytest.raises(ValidationError):
        DynamicObstacle(
            obstacle_id=ObstacleId("dyn-bad"),
            position=GridCoord(x=1, y=2),
            activated_at_tick=5,
            expires_at_tick=5,
        )

    # Dynamic obstacle without expiry is valid; blank label and out-of-bounds cell_at rejected.
    persistent_dyn = DynamicObstacle(
        obstacle_id=ObstacleId("dyn-open"),
        position=GridCoord(x=0, y=0),
        activated_at_tick=0,
        expires_at_tick=None,
    )
    assert persistent_dyn.expires_at_tick is None

    with pytest.raises(ValidationError):
        Station(
            station_id=StationId("p-blank"),
            position=GridCoord(x=0, y=0),
            station_type=StationType.PICKUP,
            label="   ",
        )

    warehouse = WarehouseMap(
        map_id=MapId("wh-imm"),
        width=2,
        height=2,
        cells=tuple(_build_grid_cells(2, 2)),
    )
    with pytest.raises(ValueError, match="out of bounds"):
        warehouse.cell_at(GridCoord(x=2, y=0))
    with pytest.raises(ValidationError):
        warehouse.width = 5
