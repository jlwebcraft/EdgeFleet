"""Unit tests for EventScheduleQueue deterministic scheduling and ordering."""

from __future__ import annotations

import pytest

from edgefleet.domain.events import EventCategory
from edgefleet.domain.identifiers import EventId, RobotId, TaskId
from edgefleet.simulation.clock import ClockError
from edgefleet.simulation.events import (
    EventScheduleQueue,
    EventSchedulingError,
    ScheduledEvent,
)


def test_scheduled_events_deterministic_ordering_across_ticks() -> None:
    queue_a = EventScheduleQueue()
    queue_b = EventScheduleQueue()

    events = [
        ScheduledEvent(
            event_id=EventId("evt-2"),
            scheduled_tick=2,
            category=EventCategory.TASK_UPDATED,
            entity_id=TaskId("task-02"),
        ),
        ScheduledEvent(
            event_id=EventId("evt-1"),
            scheduled_tick=2,
            category=EventCategory.FAULT_INJECTED,
            entity_id=RobotId("robot-02"),
        ),
        ScheduledEvent(
            event_id=EventId("evt-0"),
            scheduled_tick=2,
            category=EventCategory.FAULT_INJECTED,
            entity_id=RobotId("robot-01"),
        ),
        ScheduledEvent(
            event_id=EventId("evt-3"),
            scheduled_tick=1,
            category=EventCategory.OBSTACLE_UPDATED,
            entity_id="obs-1",
        ),
    ]

    for ev in events:
        queue_a.schedule(ev, current_tick=0)
    # Schedule in reverse order into queue_b to confirm category/entity ordering is deterministic.
    for ev in reversed(events):
        queue_b.schedule(ev, current_tick=0)

    tick1 = queue_a.pop_for_tick(1)
    assert [e.event_id for e in tick1] == [EventId("evt-3")]
    assert queue_a.pending_for_tick(1) == ()

    tick2_a = queue_a.pop_for_tick(2)
    tick2_b = queue_b.pop_for_tick(2)
    assert tick2_a == tick2_b
    # fault_injected < task_updated, and robot-01 < robot-02
    assert [e.event_id for e in tick2_a] == [
        EventId("evt-0"),
        EventId("evt-1"),
        EventId("evt-2"),
    ]


def test_past_tick_and_duplicate_event_ids_rejected() -> None:
    queue = EventScheduleQueue()
    past = ScheduledEvent(
        event_id=EventId("evt-past"),
        scheduled_tick=2,
        category=EventCategory.TASK_UPDATED,
    )
    with pytest.raises(EventSchedulingError, match="past tick"):
        queue.schedule(past, current_tick=3)

    valid = ScheduledEvent(
        event_id=EventId("evt-dup"),
        scheduled_tick=4,
        category=EventCategory.TASK_UPDATED,
    )
    queue.schedule(valid, current_tick=3)
    with pytest.raises(EventSchedulingError, match="Duplicate"):
        queue.schedule(valid, current_tick=3)

    # Popping tick 4 leaves no pending events at tick 4; invalid ticks fail strictly.
    assert [e.event_id for e in queue.pop_for_tick(4)] == [EventId("evt-dup")]
    assert queue.pending_for_tick(4) == ()
    for bad_tick in (-1, True):
        with pytest.raises(ClockError):
            queue.pending_for_tick(bad_tick)
        with pytest.raises(ClockError):
            queue.pop_for_tick(bad_tick)
