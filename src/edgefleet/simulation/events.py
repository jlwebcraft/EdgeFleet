"""Deterministic scheduled input events and emitted event drafts (ADR-001, ADR-004)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator

from edgefleet.domain.events import EventCategory
from edgefleet.domain.identifiers import (
    DomainIdentifier,
    EventId,
    FrozenJsonField,
    FrozenJsonMap,
    normalize_identifier_str,
)
from edgefleet.domain.timing import SimulationTick
from edgefleet.simulation.clock import validate_strict_tick


class EventSchedulingError(ValueError):
    """Raised when scheduling a past, invalid, or duplicate external simulation event."""


class EventEmissionError(ValueError):
    """Raised when emitting or recording simulation events violates ordering or uniqueness."""


class ScheduledEvent(BaseModel):
    """Immutable external input event scheduled for Stage 1 injection at ``scheduled_tick``."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    event_id: EventId
    scheduled_tick: SimulationTick
    category: EventCategory
    entity_id: DomainIdentifier | str | None = None
    payload: FrozenJsonField = Field(default_factory=FrozenJsonMap)

    @field_validator("entity_id", mode="before")
    @classmethod
    def _normalize_entity_id(cls, value: object) -> str | None:
        if value is None:
            return None
        if isinstance(value, DomainIdentifier):
            return value.root
        return normalize_identifier_str(value)


class EventDraft(BaseModel):
    """Engine-internal event specification collected prior to Stage 6 sequence assignment."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    event_id: EventId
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


class EventScheduleQueue:
    """Deterministic FIFO/sorted queue for external Stage 1 scheduled events.

    Events are indexed by exact ``scheduled_tick`` (never silently moved to another
    tick), reject duplicate ``event_id`` values, reject past ticks relative to
    ``current_tick``, and retrieve same-tick entries in ADR-004 deterministic order.
    """

    def __init__(self) -> None:
        self._buckets: dict[int, list[tuple[int, ScheduledEvent]]] = {}
        self._seen_event_ids: set[EventId] = set()
        self._arrival_counter: int = 0

    @staticmethod
    def _sort_key(entry: tuple[int, ScheduledEvent]) -> tuple[str, str, str, int]:
        arrival_order, event = entry
        entity = str(event.entity_id) if event.entity_id is not None else ""
        return (event.category.value, entity, event.event_id.root, arrival_order)

    def schedule(self, event: ScheduledEvent, *, current_tick: int = 0) -> None:
        """Schedule ``event`` for injection at ``event.scheduled_tick``."""
        validated_current = validate_strict_tick(current_tick)
        if event.scheduled_tick < validated_current:
            msg = (
                f"Cannot schedule event '{event.event_id}' for past tick "
                f"{event.scheduled_tick} when current_tick is {validated_current}."
            )
            raise EventSchedulingError(msg)
        if event.event_id in self._seen_event_ids:
            msg = f"Duplicate ScheduledEvent event_id '{event.event_id}' is not allowed."
            raise EventSchedulingError(msg)

        self._seen_event_ids.add(event.event_id)
        entry = (self._arrival_counter, event)
        self._arrival_counter += 1
        self._buckets.setdefault(event.scheduled_tick, []).append(entry)

    def pending_for_tick(self, tick: int) -> tuple[ScheduledEvent, ...]:
        """Return scheduled events for ``tick`` in deterministic order without removing them."""
        validated_tick = validate_strict_tick(tick)
        entries = self._buckets.get(validated_tick, [])
        ordered = sorted(entries, key=self._sort_key)
        return tuple(event for _, event in ordered)

    def pop_for_tick(self, tick: int) -> tuple[ScheduledEvent, ...]:
        """Remove and return all scheduled events for ``tick`` in deterministic order."""
        validated_tick = validate_strict_tick(tick)
        entries = self._buckets.pop(validated_tick, [])
        ordered = sorted(entries, key=self._sort_key)
        return tuple(event for _, event in ordered)
