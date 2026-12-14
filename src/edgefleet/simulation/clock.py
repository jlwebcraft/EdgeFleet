"""Deterministic logical simulation clock aligned with ADR-001 and ADR-004."""

from __future__ import annotations

from edgefleet.domain.timing import SimulationTimeContract


class ClockError(ValueError):
    """Raised on invalid tick values or non-monotonic clock operations."""


def validate_strict_tick(value: object) -> int:
    """Validate that ``value`` is a non-negative integer tick (rejecting booleans)."""
    if isinstance(value, bool) or not isinstance(value, int):
        msg = f"Simulation tick must be a non-negative integer, got {type(value).__name__}."
        raise ClockError(msg)
    if value < 0:
        msg = f"Simulation tick must be non-negative, got {value}."
        raise ClockError(msg)
    return value


class SimulationClock:
    """Monotonic logical tick clock independent of wall-clock time.

    Starts at tick ``0`` and advances strictly by ``+1`` per completed tick.
    Optional ``tick_duration_s`` on ``time_contract`` is reporting metadata only.
    """

    def __init__(self, *, time_contract: SimulationTimeContract | None = None) -> None:
        self._time_contract = time_contract or SimulationTimeContract()
        self._current_tick: int = self._time_contract.initial_tick

    @property
    def current_tick(self) -> int:
        """Return the current logical simulation tick (read-only)."""
        return self._current_tick

    @property
    def time_contract(self) -> SimulationTimeContract:
        """Return the immutable ``SimulationTimeContract`` governing this clock."""
        return self._time_contract

    @property
    def elapsed_seconds(self) -> float | None:
        """Return simulated seconds elapsed if ``tick_duration_s`` is configured, else None."""
        if self._time_contract.tick_duration_s is None:
            return None
        return self._time_contract.ticks_to_seconds(self._current_tick)

    def advance(self) -> int:
        """Advance logical time by exactly ``+1`` tick and return the new tick."""
        self._current_tick += self._time_contract.tick_increment
        return self._current_tick

    def advance_to(self, target_tick: int) -> int:
        """Advance to ``target_tick`` strictly if it equals ``current_tick + 1``."""
        validated = validate_strict_tick(target_tick)
        expected = self._current_tick + self._time_contract.tick_increment
        if validated != expected:
            msg = (
                f"Clock can only advance monotonically by +1 from {self._current_tick} "
                f"to {expected}; got {validated}."
            )
            raise ClockError(msg)
        self._current_tick = validated
        return self._current_tick
