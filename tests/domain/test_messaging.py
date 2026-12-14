"""Unit tests for MessageEnvelope domain model (ADR-007)."""

from __future__ import annotations

import math

import pytest
from pydantic import ValidationError

from edgefleet.domain.identifiers import FrozenJsonMap, MessageId, RobotId
from edgefleet.domain.messaging import MessageEnvelope, MessageType


def test_valid_message_envelope_immutability_and_serialization() -> None:
    msg = MessageEnvelope(
        schema_version=1,
        message_id=MessageId("msg-001"),
        sender_id=RobotId("robot-01"),
        sim_tick=10,
        sequence_number=3,
        expires_at_tick=15,
        message_type=MessageType.INTENT,
        payload={"goal": {"x": 2, "y": 4}, "steps": (1, 2)},
    )
    assert isinstance(msg.payload, FrozenJsonMap)
    with pytest.raises(TypeError):
        msg.payload["tamper"] = True  # type: ignore[index]

    round_trip = MessageEnvelope.model_validate_json(msg.model_dump_json())
    assert round_trip == msg


@pytest.mark.parametrize("msg_type", list(MessageType))
def test_all_message_types_supported(msg_type: MessageType) -> None:
    msg = MessageEnvelope(
        schema_version=1,
        message_id=MessageId(f"msg-{msg_type.value}"),
        sender_id=RobotId("r1"),
        sim_tick=0,
        sequence_number=0,
        expires_at_tick=2,
        message_type=msg_type,
        payload={"ok": True},
    )
    assert msg.message_type is msg_type


def test_invalid_message_metadata_and_payload_rejected() -> None:
    base_kwargs = {
        "schema_version": 1,
        "message_id": MessageId("msg-1"),
        "sender_id": RobotId("r1"),
        "sim_tick": 5,
        "sequence_number": 0,
        "expires_at_tick": 8,
        "message_type": MessageType.HEARTBEAT,
        "payload": {"alive": True},
    }

    with pytest.raises(ValidationError):
        MessageEnvelope.model_validate({**base_kwargs, "sim_tick": -1})

    with pytest.raises(ValidationError):
        MessageEnvelope.model_validate({**base_kwargs, "sequence_number": -1})

    with pytest.raises(ValidationError):
        MessageEnvelope.model_validate({**base_kwargs, "expires_at_tick": 5})

    with pytest.raises(ValidationError):
        MessageEnvelope.model_validate({**base_kwargs, "schema_version": 0})

    with pytest.raises(ValidationError):
        MessageEnvelope.model_validate({**base_kwargs, "schema_version": True})

    with pytest.raises(ValidationError):
        MessageEnvelope.model_validate({**base_kwargs, "payload": {"eta": math.nan}})

    with pytest.raises(ValidationError):
        MessageEnvelope.model_validate({**base_kwargs, "expires_at_tick": 4})

    with pytest.raises(ValidationError):
        MessageEnvelope.model_validate({**base_kwargs, "sim_tick": True})

    with pytest.raises(ValidationError):
        MessageEnvelope.model_validate({**base_kwargs, "sequence_number": False})
