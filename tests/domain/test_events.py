"""Unit tests for SimulationEvent domain model (ADR-001, ADR-004)."""

from __future__ import annotations

import math

import pytest
from pydantic import ValidationError

from edgefleet.domain.events import EventCategory, SimulationEvent
from edgefleet.domain.identifiers import EventId, FrozenJsonMap, RobotId


def test_valid_simulation_event_ordering_and_serialization() -> None:
    ev1 = SimulationEvent(
        event_id=EventId("evt-1"),
        sim_tick=2,
        sequence_id=0,
        category=EventCategory.ROBOT_MOVED,
        entity_id=RobotId("robot-01"),
        data={"from": (0, 0), "to": (1, 0)},
    )
    ev2 = SimulationEvent(
        event_id=EventId("evt-2"),
        sim_tick=2,
        sequence_id=1,
        category=EventCategory.TASK_UPDATED,
        entity_id="task-01",
    )

    assert ev1.entity_id == "robot-01"
    assert ev2.data == FrozenJsonMap({})
    assert sorted([ev2, ev1], key=lambda item: item.sort_key) == [ev1, ev2]

    round_trip = SimulationEvent.model_validate_json(ev1.model_dump_json())
    assert round_trip == ev1


def test_invalid_simulation_event_fields_rejected() -> None:
    with pytest.raises(ValidationError):
        SimulationEvent(
            event_id=EventId("evt-bad-tick"),
            sim_tick=-1,
            sequence_id=0,
            category=EventCategory.SIMULATION_STEPPED,
        )

    with pytest.raises(ValidationError):
        SimulationEvent(
            event_id=EventId("evt-bad-seq"),
            sim_tick=0,
            sequence_id=-1,
            category=EventCategory.SIMULATION_STEPPED,
        )

    with pytest.raises(ValidationError):
        SimulationEvent(
            event_id=EventId("evt-bad-entity"),
            sim_tick=0,
            sequence_id=0,
            category=EventCategory.SIMULATION_STEPPED,
            entity_id="   ",
        )

    with pytest.raises(ValidationError):
        SimulationEvent(
            event_id=EventId("evt-bad-data"),
            sim_tick=0,
            sequence_id=0,
            category=EventCategory.SIMULATION_STEPPED,
            data={"metric": math.inf},
        )

    # Identical (sim_tick, sequence_id) breaks ties deterministically via category/entity/event_id.
    ev_a = SimulationEvent(
        event_id=EventId("evt-b"),
        sim_tick=1,
        sequence_id=0,
        category=EventCategory.ROBOT_MOVED,
        entity_id="robot-02",
    )
    ev_b = SimulationEvent(
        event_id=EventId("evt-a"),
        sim_tick=1,
        sequence_id=0,
        category=EventCategory.ROBOT_MOVED,
        entity_id="robot-01",
    )
    assert sorted([ev_a, ev_b], key=lambda item: item.sort_key) == [ev_b, ev_a]
