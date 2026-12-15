"""Immutable agent-owned local intent representation (Roadmap 3.3)."""

from __future__ import annotations

import json
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator

from edgefleet.domain.geometry import GridCoord, MovementDirection
from edgefleet.domain.identifiers import _UNSET, RobotId, _UnsetType
from edgefleet.domain.navigation import Path
from edgefleet.domain.timing import SimulationTick


class IntentStatus(StrEnum):
    """Explicit lifecycle state of an agent's local intention (not robot or task status)."""

    PROPOSED = "proposed"
    ACTIVE = "active"
    BLOCKED = "blocked"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class LocalIntent(BaseModel):
    """Immutable snapshot of one robot agent's local goal, route, and action intent.

    All temporal fields use logical ``SimulationTick`` integers (`ADR-004`).
    ``intent_version`` tracks local intent revisions only and stays distinct from
    ``RobotState.state_version`` and ``TaskState.ownership_epoch``.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    robot_id: RobotId
    goal: GridCoord
    next_action: MovementDirection | None = None
    planned_route: Path = Field(default_factory=Path)
    priority: StrictInt = Field(default=0, ge=0)
    status: IntentStatus = IntentStatus.PROPOSED
    created_at_tick: SimulationTick = 0
    updated_at_tick: SimulationTick = 0
    intent_version: StrictInt = Field(default=0, ge=0)

    @model_validator(mode="after")
    def _validate_intent_consistency(self) -> LocalIntent:
        if self.updated_at_tick < self.created_at_tick:
            msg = (
                f"LocalIntent for '{self.robot_id}' has updated_at_tick={self.updated_at_tick} "
                f"earlier than created_at_tick={self.created_at_tick}."
            )
            raise ValueError(msg)

        if self.planned_route.is_available:
            if self.planned_route.goal != self.goal:
                route_goal = (
                    self.planned_route.goal.as_tuple()
                    if self.planned_route.goal is not None
                    else None
                )
                msg = (
                    f"Non-empty planned_route terminal waypoint {route_goal} "
                    f"must match intent goal {self.goal.as_tuple()}."
                )
                raise ValueError(msg)

            if len(self.planned_route.waypoints) >= 2 and self.next_action is not None:
                first = self.planned_route.waypoints[0]
                second = self.planned_route.waypoints[1]
                expected_next = first.step(self.next_action)
                if expected_next != second:
                    msg = (
                        f"next_action={self.next_action.value!r} from {first.as_tuple()} leads "
                        f"to {expected_next.as_tuple()}, contradicting planned_route next "
                        f"waypoint {second.as_tuple()}."
                    )
                    raise ValueError(msg)

        return self

    def with_updates(
        self,
        *,
        goal: GridCoord | _UnsetType = _UNSET,
        next_action: MovementDirection | _UnsetType | None = _UNSET,
        planned_route: Path | _UnsetType = _UNSET,
        priority: int | _UnsetType = _UNSET,
        status: IntentStatus | _UnsetType = _UNSET,
        updated_at_tick: int | _UnsetType = _UNSET,
        intent_version: int | _UnsetType = _UNSET,
    ) -> LocalIntent:
        """Return a newly validated ``LocalIntent`` snapshot with updated fields."""
        payload: dict[str, object] = {
            "robot_id": self.robot_id,
            "goal": self.goal if goal is _UNSET else goal,
            "next_action": self.next_action if next_action is _UNSET else next_action,
            "planned_route": self.planned_route if planned_route is _UNSET else planned_route,
            "priority": self.priority if priority is _UNSET else priority,
            "status": self.status if status is _UNSET else status,
            "created_at_tick": self.created_at_tick,
            "updated_at_tick": (
                self.updated_at_tick if updated_at_tick is _UNSET else updated_at_tick
            ),
            "intent_version": self.intent_version if intent_version is _UNSET else intent_version,
        }
        return type(self).model_validate(payload)

    def to_canonical_json(self, *, indent: int | None = 2) -> str:
        """Serialize this intent into deterministic, sorted-key JSON."""
        return json.dumps(self.model_dump(mode="json"), sort_keys=True, indent=indent)
