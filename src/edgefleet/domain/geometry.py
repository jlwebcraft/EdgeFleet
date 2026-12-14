"""Spatial coordinate and 4-connected movement contracts consistent with ADR-002."""

from __future__ import annotations

from enum import StrEnum
from typing import Final

from pydantic import BaseModel, ConfigDict, Field, StrictInt

from edgefleet.domain.identifiers import validate_finite_float


class MovementDirection(StrEnum):
    """Supported grid movement actions and stationary wait (ADR-002).

    Spatial movement is strictly 4-connected (`NORTH`, `EAST`, `SOUTH`, `WEST`)
    with uniform spatial cost ``1``. ``WAIT`` is a stationary action consuming
    one simulation tick whose path-planning penalty is configured separately.
    """

    NORTH = "north"
    EAST = "east"
    SOUTH = "south"
    WEST = "west"
    WAIT = "wait"

    @property
    def delta(self) -> tuple[int, int]:
        """Return ``(dx, dy)`` grid displacement for this action."""
        return _DIRECTION_DELTAS[self]

    @property
    def is_cardinal(self) -> bool:
        """Return whether this direction produces a 4-connected spatial move."""
        return self is not MovementDirection.WAIT

    @property
    def is_wait(self) -> bool:
        """Return whether this action is a stationary wait."""
        return self is MovementDirection.WAIT

    @property
    def tick_cost(self) -> int:
        """Return logical simulation ticks consumed by executing this action (always 1)."""
        return 1

    def step_cost(self, *, wait_cost: float | None = None) -> float:
        """Return path-planning step cost, requiring explicit configuration for ``WAIT``."""
        if self.is_cardinal:
            return 1.0
        if wait_cost is None:
            msg = "WAIT path-planning cost must be explicitly configured and cannot be assumed."
            raise ValueError(msg)
        validated = validate_finite_float(wait_cost)
        if validated < 0.0:
            msg = "WAIT path-planning cost must be non-negative."
            raise ValueError(msg)
        return validated


_DIRECTION_DELTAS: Final[dict[MovementDirection, tuple[int, int]]] = {
    MovementDirection.NORTH: (0, -1),
    MovementDirection.EAST: (1, 0),
    MovementDirection.SOUTH: (0, 1),
    MovementDirection.WEST: (-1, 0),
    MovementDirection.WAIT: (0, 0),
}

CARDINAL_DIRECTIONS: Final[tuple[MovementDirection, ...]] = (
    MovementDirection.NORTH,
    MovementDirection.EAST,
    MovementDirection.SOUTH,
    MovementDirection.WEST,
)


class GridCoord(BaseModel):
    """Immutable 2D integer grid coordinate using top-left origin (x, y).

    Per ADR-002:
    - ``x`` increases east/right (horizontal column index, ``>= 0``).
    - ``y`` increases south/down (vertical row index, ``>= 0``).
    - Internal matrix storage indexes ``grid[row][col] == grid[y][x]``.
    - Upper bounds (``x < width``, ``y < height``) are validated by ``WarehouseMap``.

    Per ADR-011:
    - Total ordering compares ``(x, y)`` lexicographically for canonical undirected
      edge normalization.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    x: StrictInt = Field(ge=0, description="Zero-based column index increasing east/right.")
    y: StrictInt = Field(ge=0, description="Zero-based row index increasing south/down.")

    def as_tuple(self) -> tuple[int, int]:
        """Return the raw ``(x, y)`` integer tuple."""
        return (self.x, self.y)

    def to_row_col(self) -> tuple[int, int]:
        """Convert ``GridCoord(x, y)`` to matrix ``(row, column) == (y, x)`` indexing."""
        return (self.y, self.x)

    @classmethod
    def from_row_col(cls, row: int, col: int) -> GridCoord:
        """Construct a validated ``GridCoord(x=col, y=row)`` from matrix ``(row, col)`` indices."""
        return cls(x=col, y=row)

    def step(self, direction: MovementDirection) -> GridCoord:
        """Return the resulting ``GridCoord`` after applying ``direction`` displacement."""
        dx, dy = direction.delta
        return GridCoord(x=self.x + dx, y=self.y + dy)

    def manhattan_distance(self, other: GridCoord) -> int:
        """Compute L1 Manhattan distance to another grid coordinate (ADR-002)."""
        return abs(self.x - other.x) + abs(self.y - other.y)

    def __lt__(self, other: object) -> bool:
        if not isinstance(other, GridCoord):
            return NotImplemented
        return (self.x, self.y) < (other.x, other.y)

    def __le__(self, other: object) -> bool:
        if not isinstance(other, GridCoord):
            return NotImplemented
        return (self.x, self.y) <= (other.x, other.y)

    def __gt__(self, other: object) -> bool:
        if not isinstance(other, GridCoord):
            return NotImplemented
        return (self.x, self.y) > (other.x, other.y)

    def __ge__(self, other: object) -> bool:
        if not isinstance(other, GridCoord):
            return NotImplemented
        return (self.x, self.y) >= (other.x, other.y)
