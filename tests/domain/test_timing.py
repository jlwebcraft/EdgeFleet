"""Unit tests for simulation time contracts and tick validation consistency."""

from __future__ import annotations

import math

import pytest
from pydantic import ValidationError

from edgefleet.domain.events import EventCategory, SimulationEvent
from edgefleet.domain.geometry import GridCoord
from edgefleet.domain.identifiers import EventId, MessageId, ReservationId, RobotId
from edgefleet.domain.messaging import MessageEnvelope, MessageType
from edgefleet.domain.reservation import EdgeReservation, VertexReservation
from edgefleet.domain.timing import SimulationTimeContract


def test_simulation_time_contract_defaults_and_unit_conversion() -> None:
    contract = SimulationTimeContract()
    assert contract.initial_tick == 0
    assert contract.tick_increment == 1
    assert contract.min_p2p_delay_ticks == 1
    assert contract.tick_duration_s is None

    with pytest.raises(ValueError, match="tick_duration_s"):
        contract.ticks_to_seconds(5)

    timed = SimulationTimeContract(tick_duration_s=0.5)
    assert timed.ticks_to_seconds(0) == 0.0
    assert timed.ticks_to_seconds(6) == 3.0

    for bad_ticks in (-1, True, 1.5, "2"):
        with pytest.raises(ValidationError):
            timed.ticks_to_seconds(bad_ticks)  # type: ignore[arg-type]


@pytest.mark.parametrize("bad_duration", [0.0, -0.5, math.nan, math.inf, True, "1.0"])
def test_invalid_tick_duration_rejected(bad_duration: object) -> None:
    with pytest.raises(ValidationError):
        SimulationTimeContract.model_validate({"tick_duration_s": bad_duration})


@pytest.mark.parametrize("bad_tick", [-1, True, 1.5, "0"])
def test_consistent_tick_validation_across_domain_models(bad_tick: object) -> None:
    with pytest.raises(ValidationError):
        SimulationEvent.model_validate(
            {
                "event_id": EventId("e1"),
                "sim_tick": bad_tick,
                "sequence_id": 0,
                "category": EventCategory.SIMULATION_STARTED,
            }
        )

    with pytest.raises(ValidationError):
        VertexReservation.model_validate(
            {
                "reservation_id": ReservationId("vr1"),
                "owner_id": RobotId("r1"),
                "cell": GridCoord(x=0, y=0),
                "tick": bad_tick,
                "expires_at_tick": 5,
            }
        )

    with pytest.raises(ValidationError):
        EdgeReservation.model_validate(
            {
                "reservation_id": ReservationId("er1"),
                "owner_id": RobotId("r1"),
                "from_cell": GridCoord(x=0, y=0),
                "to_cell": GridCoord(x=1, y=0),
                "tick": bad_tick,
                "expires_at_tick": 5,
            }
        )

    with pytest.raises(ValidationError):
        MessageEnvelope.model_validate(
            {
                "message_id": MessageId("m1"),
                "sender_id": RobotId("r1"),
                "sim_tick": bad_tick,
                "sequence_number": 0,
                "expires_at_tick": 5,
                "message_type": MessageType.HEARTBEAT,
                "payload": {},
            }
        )
