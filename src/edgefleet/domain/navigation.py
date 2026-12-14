"""Ordered grid path value representation aligned with ADR-002."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, model_validator

from edgefleet.domain.geometry import GridCoord
from edgefleet.domain.identifiers import FiniteFloat


class Path(BaseModel):
    """Immutable planned or executed waypoint sequence on a 4-connected grid.

    An empty ``waypoints`` tuple explicitly represents an unavailable or no-path
    result with ``total_cost == 0.0``. Non-empty paths enforce consecutive
    4-connected steps (cardinal Manhattan distance ``1`` or stationary wait ``0``)
    per ADR-002.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    waypoints: tuple[GridCoord, ...] = ()
    total_cost: FiniteFloat = Field(default=0.0, ge=0.0)

    @model_validator(mode="after")
    def _validate_path_consistency(self) -> Path:
        if not self.waypoints and self.total_cost != 0.0:
            msg = "An empty/unavailable Path must have total_cost equal to 0.0."
            raise ValueError(msg)
        for index in range(len(self.waypoints) - 1):
            current = self.waypoints[index]
            nxt = self.waypoints[index + 1]
            if current.manhattan_distance(nxt) > 1:
                msg = (
                    f"Consecutive waypoints {current.as_tuple()} -> {nxt.as_tuple()} "
                    "violate ADR-002 4-connected movement."
                )
                raise ValueError(msg)
        return self

    @property
    def is_empty(self) -> bool:
        """Return whether no waypoints are present (unavailable/no-path)."""
        return len(self.waypoints) == 0

    @property
    def is_available(self) -> bool:
        """Return whether at least one waypoint is present."""
        return len(self.waypoints) > 0

    @property
    def step_count(self) -> int:
        """Return the number of tick transitions across ``waypoints``."""
        return max(0, len(self.waypoints) - 1)

    @property
    def start(self) -> GridCoord | None:
        """Return the origin waypoint, or None if unavailable."""
        return self.waypoints[0] if self.waypoints else None

    @property
    def goal(self) -> GridCoord | None:
        """Return the terminal waypoint, or None if unavailable."""
        return self.waypoints[-1] if self.waypoints else None
