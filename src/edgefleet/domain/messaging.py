"""Domain-level peer-to-peer message envelope representations aligned with ADR-007."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator

from edgefleet.domain.identifiers import FrozenJsonField, MessageId, RobotId
from edgefleet.domain.timing import PositiveSimulationTick, SimulationTick


class MessageType(StrEnum):
    """Discriminated peer-to-peer coordination message categories (ADR-007)."""

    STATE = "state"
    INTENT = "intent"
    RESERVATION = "reservation"
    NEGOTIATION = "negotiation"
    TASK_CLAIM = "task_claim"
    HEARTBEAT = "heartbeat"
    ACK = "ack"


class MessageEnvelope(BaseModel):
    """Immutable domain representation of a versioned P2P message envelope.

    Wire serialization codecs (`MessageCodec`) and transport adapters remain
    deferred to Phase 5 per ADR-007 and ADR-006.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: StrictInt = Field(default=1, ge=1)
    message_id: MessageId
    sender_id: RobotId
    sim_tick: SimulationTick
    sequence_number: StrictInt = Field(ge=0)
    expires_at_tick: PositiveSimulationTick
    message_type: MessageType
    payload: FrozenJsonField

    @model_validator(mode="after")
    def _validate_expiry_after_tick(self) -> MessageEnvelope:
        if self.expires_at_tick <= self.sim_tick:
            msg = "MessageEnvelope expires_at_tick must be strictly greater than sim_tick."
            raise ValueError(msg)
        return self
