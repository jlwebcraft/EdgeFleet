"""Unit tests for GridCoord geometry value object (ADR-002, ADR-011)."""

from __future__ import annotations

import math

import pytest
from pydantic import ValidationError

from edgefleet.domain.geometry import CARDINAL_DIRECTIONS, GridCoord, MovementDirection
from edgefleet.domain.identifiers import MapId
from edgefleet.domain.warehouse import Cell, WarehouseMap


def test_valid_grid_coord_equality_hashing_and_ordering() -> None:
    a = GridCoord(x=0, y=0)
    b = GridCoord(x=1, y=0)
    c = GridCoord(x=0, y=1)

    assert a.as_tuple() == (0, 0)
    assert a == GridCoord(x=0, y=0)
    assert hash(a) == hash(GridCoord(x=0, y=0))
    assert a < c < b
    assert a.manhattan_distance(GridCoord(x=2, y=3)) == 5


@pytest.mark.parametrize(("x", "y"), [(-1, 0), (0, -1), (-3, -2)])
def test_negative_coordinates_rejected(x: int, y: int) -> None:
    with pytest.raises(ValidationError):
        GridCoord(x=x, y=y)


@pytest.mark.parametrize(
    ("x", "y"),
    [(1.0, 0), (0, 2.5), (True, 0), (0, False), ("1", 0)],
)
def test_non_strict_int_coordinates_rejected(x: object, y: object) -> None:
    with pytest.raises(ValidationError):
        GridCoord(x=x, y=y)  # type: ignore[arg-type]


def test_grid_coord_is_immutable_and_forbids_extras() -> None:
    coord = GridCoord(x=2, y=3)
    with pytest.raises(ValidationError):
        coord.x = 5

    with pytest.raises(ValidationError):
        GridCoord.model_validate({"x": 1, "y": 2, "z": 3})


def test_row_col_conversion_and_map_upper_bound_separation() -> None:
    coord = GridCoord(x=2, y=1)
    assert coord.to_row_col() == (1, 2)
    assert GridCoord.from_row_col(row=1, col=2) == coord

    # No arbitrary global ceiling exists on GridCoord; map bounds belong to WarehouseMap.
    far_coord = GridCoord(x=1000, y=2000)
    assert far_coord.to_row_col() == (2000, 1000)

    cells = tuple(Cell(coord=GridCoord(x=x, y=y)) for y in range(2) for x in range(3))
    warehouse = WarehouseMap(map_id=MapId("m1"), width=3, height=2, cells=cells)
    row, col = coord.to_row_col()
    assert warehouse.cell_at(coord) == cells[row * warehouse.width + col]
    assert warehouse.in_bounds(far_coord) is False

    for bad_row, bad_col in [(-1, 0), (0, -1), (True, 0), (0, 1.5)]:
        with pytest.raises(ValidationError):
            GridCoord.from_row_col(row=bad_row, col=bad_col)  # type: ignore[arg-type]


def test_movement_directions_ordering_deltas_and_costs() -> None:
    assert len(MovementDirection) == 5
    assert CARDINAL_DIRECTIONS == (
        MovementDirection.NORTH,
        MovementDirection.EAST,
        MovementDirection.SOUTH,
        MovementDirection.WEST,
    )
    assert [d.delta for d in CARDINAL_DIRECTIONS] == [(0, -1), (1, 0), (0, 1), (-1, 0)]
    assert MovementDirection.WAIT.delta == (0, 0)

    origin = GridCoord(x=0, y=0)
    assert origin.step(MovementDirection.EAST) == GridCoord(x=1, y=0)
    assert origin.step(MovementDirection.SOUTH) == GridCoord(x=0, y=1)
    assert GridCoord(x=1, y=1).step(MovementDirection.NORTH) == GridCoord(x=1, y=0)
    assert GridCoord(x=1, y=1).step(MovementDirection.WEST) == GridCoord(x=0, y=1)
    assert GridCoord(x=2, y=3).step(MovementDirection.WAIT) == GridCoord(x=2, y=3)

    with pytest.raises(ValidationError):
        origin.step(MovementDirection.NORTH)
    with pytest.raises(ValidationError):
        origin.step(MovementDirection.WEST)

    for direction in CARDINAL_DIRECTIONS:
        assert direction.is_cardinal is True
        assert direction.is_wait is False
        assert direction.tick_cost == 1
        assert direction.step_cost() == 1.0

    assert MovementDirection.WAIT.is_cardinal is False
    assert MovementDirection.WAIT.is_wait is True
    assert MovementDirection.WAIT.tick_cost == 1
    assert MovementDirection.WAIT.step_cost(wait_cost=0.0) == 0.0
    assert MovementDirection.WAIT.step_cost(wait_cost=0.5) == 0.5
    assert MovementDirection.WAIT.step_cost(wait_cost=2.0) == 2.0

    with pytest.raises(ValueError, match="explicitly configured"):
        MovementDirection.WAIT.step_cost()
    with pytest.raises(ValueError, match="non-negative"):
        MovementDirection.WAIT.step_cost(wait_cost=-0.1)
    for bad_wait in (math.nan, math.inf, True):
        with pytest.raises(ValueError):
            MovementDirection.WAIT.step_cost(wait_cost=bad_wait)
