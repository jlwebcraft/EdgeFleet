"""Unit tests for ADR-011 VertexReservation and EdgeReservation models."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from edgefleet.domain.geometry import GridCoord
from edgefleet.domain.identifiers import ReservationId, RobotId
from edgefleet.domain.reservation import EdgeReservation, VertexReservation, normalize_edge


def test_valid_vertex_and_edge_reservations() -> None:
    v = VertexReservation(
        reservation_id=ReservationId("vr-1"),
        owner_id=RobotId("r1"),
        cell=GridCoord(x=1, y=2),
        tick=4,
        sequence=2,
        expires_at_tick=5,
    )
    assert v.conflict_key == (GridCoord(x=1, y=2), 4)

    e = EdgeReservation(
        reservation_id=ReservationId("er-1"),
        owner_id=RobotId("r1"),
        from_cell=GridCoord(x=0, y=0),
        to_cell=GridCoord(x=1, y=0),
        tick=3,
        expires_at_tick=4,
    )
    assert e.from_cell == GridCoord(x=0, y=0)
    assert e.to_cell == GridCoord(x=1, y=0)
    assert e.canonical_edge == normalize_edge(GridCoord(x=1, y=0), GridCoord(x=0, y=0))
    assert EdgeReservation.model_validate_json(e.model_dump_json()) == e


def test_opposite_direction_edges_collide_on_same_tick_only() -> None:
    edge_ab_tick3 = EdgeReservation(
        reservation_id=ReservationId("er-a"),
        owner_id=RobotId("robot-a"),
        from_cell=GridCoord(x=0, y=0),
        to_cell=GridCoord(x=1, y=0),
        tick=3,
        expires_at_tick=4,
    )
    edge_ba_tick3 = EdgeReservation(
        reservation_id=ReservationId("er-b"),
        owner_id=RobotId("robot-b"),
        from_cell=GridCoord(x=1, y=0),
        to_cell=GridCoord(x=0, y=0),
        tick=3,
        expires_at_tick=4,
    )
    edge_ab_tick4 = EdgeReservation(
        reservation_id=ReservationId("er-c"),
        owner_id=RobotId("robot-b"),
        from_cell=GridCoord(x=0, y=0),
        to_cell=GridCoord(x=1, y=0),
        tick=4,
        expires_at_tick=5,
    )

    assert edge_ab_tick3.conflict_key == edge_ba_tick3.conflict_key
    assert hash(edge_ab_tick3.conflict_key) == hash(edge_ba_tick3.conflict_key)
    assert edge_ab_tick3.conflict_key != edge_ab_tick4.conflict_key


def test_rolling_horizon_created_at_tick_and_invalid_expiry_rejected() -> None:
    rolling = VertexReservation(
        reservation_id=ReservationId("vr-roll"),
        owner_id=RobotId("r1"),
        cell=GridCoord(x=0, y=1),
        tick=5,
        created_at_tick=0,
        expires_at_tick=3,
    )
    assert rolling.expires_at_tick == 3

    with pytest.raises(ValidationError):
        VertexReservation(
            reservation_id=ReservationId("vr-bad-exp"),
            owner_id=RobotId("r1"),
            cell=GridCoord(x=0, y=1),
            tick=5,
            expires_at_tick=5,
        )

    with pytest.raises(ValidationError):
        EdgeReservation(
            reservation_id=ReservationId("er-bad-exp"),
            owner_id=RobotId("r1"),
            from_cell=GridCoord(x=0, y=0),
            to_cell=GridCoord(x=1, y=0),
            tick=4,
            created_at_tick=4,
            expires_at_tick=4,
        )

    with pytest.raises(ValidationError):
        VertexReservation(
            reservation_id=ReservationId("vr-past"),
            owner_id=RobotId("r1"),
            cell=GridCoord(x=0, y=1),
            tick=2,
            created_at_tick=3,
            expires_at_tick=5,
        )


def test_adr011_pre_tick_ttl_consistency_for_vertex_and_edge() -> None:
    # ADR-011: expires_at_tick = min(reserved_tick + 1, created_tick + reservation_ttl)
    # Example: created_tick=0, reserved_tick=5, ttl=5 -> expires_at_tick=5 (exclusive at tick 5).
    vr_eq = VertexReservation(
        reservation_id=ReservationId("vr-eq"),
        owner_id=RobotId("r1"),
        cell=GridCoord(x=0, y=0),
        tick=5,
        created_at_tick=0,
        expires_at_tick=5,
    )
    er_eq = EdgeReservation(
        reservation_id=ReservationId("er-eq"),
        owner_id=RobotId("r1"),
        from_cell=GridCoord(x=0, y=0),
        to_cell=GridCoord(x=1, y=0),
        tick=5,
        created_at_tick=0,
        expires_at_tick=5,
    )
    assert vr_eq.expires_at_tick == 5
    assert er_eq.expires_at_tick == 5

    # Zero TTL (expires_at_tick == created_at_tick) is rejected consistently for both.
    with pytest.raises(ValidationError):
        VertexReservation(
            reservation_id=ReservationId("vr-zero-ttl"),
            owner_id=RobotId("r1"),
            cell=GridCoord(x=0, y=0),
            tick=5,
            created_at_tick=2,
            expires_at_tick=2,
        )

    with pytest.raises(ValidationError):
        EdgeReservation(
            reservation_id=ReservationId("er-zero-ttl"),
            owner_id=RobotId("r1"),
            from_cell=GridCoord(x=0, y=0),
            to_cell=GridCoord(x=1, y=0),
            tick=5,
            created_at_tick=2,
            expires_at_tick=2,
        )

    # When created_at_tick is omitted, expires_at_tick <= tick is rejected on edges too.
    with pytest.raises(ValidationError):
        EdgeReservation(
            reservation_id=ReservationId("er-no-created-bad"),
            owner_id=RobotId("r1"),
            from_cell=GridCoord(x=0, y=0),
            to_cell=GridCoord(x=1, y=0),
            tick=5,
            expires_at_tick=5,
        )


def test_zero_length_and_non_adjacent_edges_rejected() -> None:
    with pytest.raises(ValidationError):
        EdgeReservation(
            reservation_id=ReservationId("er-zero"),
            owner_id=RobotId("r1"),
            from_cell=GridCoord(x=1, y=1),
            to_cell=GridCoord(x=1, y=1),
            tick=2,
            expires_at_tick=3,
        )

    with pytest.raises(ValidationError):
        EdgeReservation(
            reservation_id=ReservationId("er-diag"),
            owner_id=RobotId("r1"),
            from_cell=GridCoord(x=0, y=0),
            to_cell=GridCoord(x=1, y=1),
            tick=2,
            expires_at_tick=3,
        )

    # Stationary waiting produces a VertexReservation with no EdgeReservation; bool/neg rejected.
    wait_vr = VertexReservation(
        reservation_id=ReservationId("vr-wait"),
        owner_id=RobotId("r1"),
        cell=GridCoord(x=0, y=0),
        tick=2,
        expires_at_tick=3,
    )
    assert wait_vr.conflict_key == (GridCoord(x=0, y=0), 2)
    with pytest.raises(ValidationError):
        VertexReservation.model_validate(
            {
                "reservation_id": "vr-bool",
                "owner_id": "r1",
                "cell": {"x": 0, "y": 0},
                "tick": 1,
                "expires_at_tick": True,
            }
        )
