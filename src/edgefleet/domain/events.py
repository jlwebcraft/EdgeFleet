"""Deterministic simulation event domain models aligned with ADR-001 and ADR-004."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator

from edgefleet.domain.identifiers import (
    DomainIdentifier,
    EventId,
    FrozenJsonField,
    FrozenJsonMap,
    normalize_identifier_str,
)
from edgefleet.domain.timing import SimulationTick


class EventCategory(StrEnum):
    """Structured simulation event categories emitted across tick execution."""

    SIMULATION_STARTED = "simulation_started"
    SIMULATION_STEPPED = "simulation_stepped"
    ROBOT_MOVED = "robot_moved"
    ROBOT_WAITED = "robot_waited"
    ROBOT_STATE_CHANGED = "robot_state_changed"
    COLLISION_DETECTED = "collision_detected"
    ACTION_REJECTED = "action_rejected"
    TASK_UPDATED = "task_updated"
    OBSTACLE_UPDATED = "obstacle_updated"
    MESSAGE_DELIVERED = "message_delivered"
    FAULT_INJECTED = "fault_injected"


class SimulationEvent(BaseModel):
    """Immutable simulation event ordered deterministically by logical tick and sequence.

    Per ADR-001 and ADR-004, events carry logical ``sim_tick`` and ``sequence_id``
    values without relying on wall-clock timestamps.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    event_id: EventId
    sim_tick: SimulationTick
    sequence_id: StrictInt = Field(ge=0)
    category: EventCategory
    entity_id: DomainIdentifier | str | None = None
    data: FrozenJsonField = Field(default_factory=FrozenJsonMap)

    @field_validator("entity_id", mode="before")
    @classmethod
    def _normalize_entity_id(cls, value: object) -> str | None:
        if value is None:
            return None
        if isinstance(value, DomainIdentifier):
            return value.root
        return normalize_identifier_str(value)

    @property
    def sort_key(self) -> tuple[int, int, str, str, str]:
        """Return deterministic key ``(sim_tick, sequence_id, category, entity_id, event_id)``."""
        return (
            self.sim_tick,
            self.sequence_id,
            self.category.value,
            str(self.entity_id) if self.entity_id is not None else "",
            self.event_id.root,
        )
