"""Domain-level logical simulation time and unit contracts aligned with ADR-004."""

from __future__ import annotations

from typing import Annotated, Literal, TypeAlias

from pydantic import BaseModel, ConfigDict, Field, StrictInt, TypeAdapter

from edgefleet.domain.identifiers import PositiveFiniteFloat

SimulationTick: TypeAlias = Annotated[
    StrictInt,
    Field(ge=0, description="Non-negative logical simulation tick starting at 0."),
]
PositiveSimulationTick: TypeAlias = Annotated[
    StrictInt,
    Field(ge=1, description="Strictly positive logical simulation tick (>= 1)."),
]

_SIMULATION_TICK_ADAPTER = TypeAdapter(SimulationTick)


class SimulationTimeContract(BaseModel):
    """Immutable domain specification for logical tick progression and unit conversion.

    Per ADR-001 and ADR-004:
    - Simulation logic uses non-negative integer logical ticks starting at ``0``
      and advancing by ``+1`` only after Stage 5/6 completion.
    - ``tick_duration_s`` is optional reporting metadata only and never governs
      execution scheduling or wall-clock sleeps.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    initial_tick: Literal[0] = 0
    tick_increment: Literal[1] = 1
    min_p2p_delay_ticks: PositiveSimulationTick = 1
    tick_duration_s: PositiveFiniteFloat | None = None

    def ticks_to_seconds(self, ticks: int) -> float:
        """Convert logical ``ticks`` to simulated seconds using ``tick_duration_s``."""
        validated_ticks = _SIMULATION_TICK_ADAPTER.validate_python(ticks)
        if self.tick_duration_s is None:
            msg = "tick_duration_s must be configured to convert logical ticks to seconds."
            raise ValueError(msg)
        return float(validated_ticks) * self.tick_duration_s
