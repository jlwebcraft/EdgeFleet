"""Unit tests for the Path navigation domain value object."""

from __future__ import annotations

import math

import pytest
from pydantic import ValidationError

from edgefleet.domain.geometry import GridCoord
from edgefleet.domain.navigation import Path


def test_empty_and_valid_4_connected_paths() -> None:
    empty = Path()
    assert empty.is_empty is True
    assert empty.is_available is False
    assert empty.step_count == 0
    assert empty.start is None
    assert empty.goal is None

    route = Path(
        waypoints=(
            GridCoord(x=0, y=0),
            GridCoord(x=1, y=0),
            GridCoord(x=1, y=0),  # explicit wait-in-place
            GridCoord(x=1, y=1),
        ),
        total_cost=3.0,
    )
    assert route.is_empty is False
    assert route.is_available is True
    assert route.step_count == 3
    assert route.start == GridCoord(x=0, y=0)
    assert route.goal == GridCoord(x=1, y=1)
    assert isinstance(route.waypoints, tuple)
    assert Path.model_validate_json(route.model_dump_json()) == route


def test_invalid_paths_rejected() -> None:
    with pytest.raises(ValidationError):
        Path(waypoints=(), total_cost=1.0)

    with pytest.raises(ValidationError):
        Path(waypoints=(GridCoord(x=0, y=0),), total_cost=-0.5)

    with pytest.raises(ValidationError):
        Path(waypoints=(GridCoord(x=0, y=0),), total_cost=math.nan)

    # Diagonal jump violates 4-connected ADR-002 rule.
    with pytest.raises(ValidationError):
        Path(
            waypoints=(GridCoord(x=0, y=0), GridCoord(x=1, y=1)),
            total_cost=1.0,
        )

    # Non-adjacent jump rejected.
    with pytest.raises(ValidationError):
        Path(
            waypoints=(GridCoord(x=0, y=0), GridCoord(x=2, y=0)),
            total_cost=2.0,
        )

    with pytest.raises(ValidationError):
        Path(waypoints=("bad",), total_cost=0.0)  # type: ignore[arg-type]

    with pytest.raises(ValidationError):
        Path(waypoints=(GridCoord(x=0, y=0),), total_cost=math.inf)

    with pytest.raises(ValidationError):
        Path.model_validate({"waypoints": [{"x": 0, "y": 0}], "total_cost": True})

    route = Path(waypoints=(GridCoord(x=0, y=0), GridCoord(x=1, y=0)), total_cost=1.0)
    with pytest.raises(ValidationError):
        route.total_cost = 9.0
