"""Unit tests for SimulationClock (Roadmap 2.5)."""

from __future__ import annotations

import ast
import inspect
import math

import pytest
from pydantic import ValidationError

import edgefleet.simulation.clock as clock_module
import edgefleet.simulation.events as events_module
from edgefleet.domain.timing import SimulationTimeContract
from edgefleet.simulation.clock import ClockError, SimulationClock, validate_strict_tick


def test_clock_initial_state_and_monotonic_advance() -> None:
    clock = SimulationClock()
    assert clock.current_tick == 0
    assert clock.elapsed_seconds is None

    assert clock.advance() == 1
    assert clock.current_tick == 1
    assert clock.advance_to(2) == 2
    assert clock.advance_to(3) == 3
    assert clock.current_tick == 3

    with pytest.raises(AttributeError):
        clock.current_tick = 10  # type: ignore[misc]


def test_clock_rejects_negative_boolean_jump_and_backward_ticks() -> None:
    clock = SimulationClock()
    clock.advance()
    assert clock.current_tick == 1

    for bad_tick in (-1, True, False, 1.5, "2"):
        with pytest.raises(ClockError):
            validate_strict_tick(bad_tick)
        with pytest.raises(ClockError):
            clock.advance_to(bad_tick)  # type: ignore[arg-type]

    # Backward, same-tick, and jump (> +1) moves are rejected cleanly.
    for non_monotonic in (0, 1, 3, 10):
        with pytest.raises(ClockError, match="monotonically"):
            clock.advance_to(non_monotonic)
    assert clock.current_tick == 1


def test_clock_optional_duration_metadata_and_validation() -> None:
    clock = SimulationClock(time_contract=SimulationTimeContract(tick_duration_s=0.25))
    assert clock.elapsed_seconds == 0.0
    clock.advance()
    clock.advance()
    assert clock.elapsed_seconds == 0.5

    for bad_dur in (0.0, -1.0, math.nan, math.inf, True):
        with pytest.raises(ValidationError):
            SimulationTimeContract(tick_duration_s=bad_dur)

    forbidden = {"time", "datetime", "random"}
    for mod in (clock_module, events_module):
        tree = ast.parse(inspect.getsource(mod))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name.split(".")[0] not in forbidden
            elif isinstance(node, ast.ImportFrom) and node.module is not None:
                assert node.module.split(".")[0] not in forbidden
