"""Vertex and canonical undirected-edge reservation domain models (ADR-011)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator

from edgefleet.domain.geometry import GridCoord
from edgefleet.domain.identifiers import ReservationId, RobotId
from edgefleet.domain.timing import PositiveSimulationTick, SimulationTick


class UndirectedEdge(BaseModel):
    """Canonical undirected edge connecting two distinct 4-connected adjacent cells.

    Per ADR-011, ``first < second`` in lexicographical ``GridCoord(x, y)`` order so
    opposite transitions ``A -> B`` and ``B -> A`` normalize to identical keys.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    first: GridCoord
    second: GridCoord

    @model_validator(mode="after")
    def _normalize_and_validate_edge(self) -> UndirectedEdge:
        if self.first == self.second:
            msg = (
                "UndirectedEdge endpoints must be distinct "
                "(zero-length edges use VertexReservation)."
            )
            raise ValueError(msg)
        if self.first.manhattan_distance(self.second) != 1:
            msg = (
                f"UndirectedEdge endpoints {self.first.as_tuple()} and {self.second.as_tuple()} "
                "must be 4-connected neighbors."
            )
            raise ValueError(msg)
        if self.second < self.first:
            first, second = self.second, self.first
            object.__setattr__(self, "first", first)
            object.__setattr__(self, "second", second)
        return self


def normalize_edge(from_cell: GridCoord, to_cell: GridCoord) -> UndirectedEdge:
    """Return the canonical ``UndirectedEdge`` for transition ``from_cell -> to_cell``."""
    return UndirectedEdge(first=from_cell, second=to_cell)


def _validate_reservation_expiry(
    *,
    tick: int,
    created_at_tick: int | None,
    expires_at_tick: int,
) -> None:
    if created_at_tick is None:
        if expires_at_tick <= tick:
            msg = "expires_at_tick must be strictly greater than tick."
            raise ValueError(msg)
        return
    if tick < created_at_tick:
        msg = "Reservation tick must not precede created_at_tick."
        raise ValueError(msg)
    if expires_at_tick <= created_at_tick:
        msg = "expires_at_tick must be strictly greater than created_at_tick."
        raise ValueError(msg)


class VertexReservation(BaseModel):
    """Immutable claim for a robot to occupy ``cell`` at simulation ``tick`` (ADR-011).

    Stationary and ``WAIT`` actions emit vertex reservations only (never edge reservations).
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    reservation_id: ReservationId
    owner_id: RobotId
    cell: GridCoord
    tick: SimulationTick
    sequence: StrictInt = Field(default=0, ge=0)
    created_at_tick: SimulationTick | None = None
    expires_at_tick: PositiveSimulationTick

    @model_validator(mode="after")
    def _validate_expiry(self) -> VertexReservation:
        _validate_reservation_expiry(
            tick=self.tick,
            created_at_tick=self.created_at_tick,
            expires_at_tick=self.expires_at_tick,
        )
        return self

    @property
    def conflict_key(self) -> tuple[GridCoord, int]:
        """Return the canonical ``(cell, tick)`` vertex conflict key."""
        return (self.cell, self.tick)


class EdgeReservation(BaseModel):
    """Immutable claim for exclusive traversal across an edge ending at ``tick`` (ADR-011).

    Preserves the robot's intended direction (``from_cell -> to_cell``) while
    exposing a symmetric ``UndirectedEdge`` conflict key matching opposite-direction
    swaps on the same simulation tick.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    reservation_id: ReservationId
    owner_id: RobotId
    from_cell: GridCoord
    to_cell: GridCoord
    tick: SimulationTick
    sequence: StrictInt = Field(default=0, ge=0)
    created_at_tick: SimulationTick | None = None
    expires_at_tick: PositiveSimulationTick

    @model_validator(mode="after")
    def _validate_edge_and_expiry(self) -> EdgeReservation:
        _ = normalize_edge(self.from_cell, self.to_cell)
        _validate_reservation_expiry(
            tick=self.tick,
            created_at_tick=self.created_at_tick,
            expires_at_tick=self.expires_at_tick,
        )
        return self

    @property
    def canonical_edge(self) -> UndirectedEdge:
        """Return the normalized undirected edge representation."""
        return normalize_edge(self.from_cell, self.to_cell)

    @property
    def conflict_key(self) -> tuple[UndirectedEdge, int]:
        """Return the symmetric ``(UndirectedEdge, tick)`` edge-swap conflict key."""
        return (self.canonical_edge, self.tick)
