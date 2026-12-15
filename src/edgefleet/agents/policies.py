"""Agent-local decision policies translating agent state and intent into proposals."""

from __future__ import annotations

from typing import cast

from pydantic import ValidationError

from edgefleet.agents.intent import IntentStatus, LocalIntent
from edgefleet.agents.perception import LocalPerception
from edgefleet.agents.robot import AgentDecisionError
from edgefleet.agents.state import LocalStateSnapshot
from edgefleet.domain.geometry import GridCoord, MovementDirection
from edgefleet.domain.identifiers import RobotId
from edgefleet.domain.robot import RobotAvailability, RobotState
from edgefleet.simulation.engine import AgentDecisionOutput, DeliveredMessage, ProposedAction


class LocalIntentProposalPolicy:
    """Stateless local policy converting an active ``LocalIntent`` into a ``ProposedAction``.

    Implements ``AgentDecisionPolicy`` using only agent-local inputs without invoking
    a central fleet planner, pathfinder, task allocator, or sibling agents. Stage 4
    ``ProposalValidator`` remains responsible for validating proposals against shared
    simulation invariants.
    """

    def select_decision(
        self,
        *,
        local_state: RobotState,
        perception: LocalPerception,
        local_intent: LocalIntent | None,
        local_state_snapshot: LocalStateSnapshot,
        sim_tick: int,
        inbox: tuple[DeliveredMessage, ...],
    ) -> AgentDecisionOutput:
        """Select a deterministic ``ProposedAction`` from local state and intent alone."""
        _ = (perception, local_state_snapshot, inbox)

        raw_state: object = cast(object, local_state)
        if not isinstance(raw_state, RobotState):
            msg = f"local_state must be a RobotState instance, got {type(local_state).__name__}."
            raise AgentDecisionError(msg)

        if local_intent is None:
            return _build_decision_output(
                robot_id=local_state.robot_id,
                sim_tick=sim_tick,
                direction=MovementDirection.WAIT,
                target_cell=local_state.position,
            )

        raw_intent: object = cast(object, local_intent)
        if not isinstance(raw_intent, LocalIntent):
            msg = f"local_intent must be a LocalIntent instance, got {type(local_intent).__name__}."
            raise AgentDecisionError(msg)

        if local_intent.robot_id != local_state.robot_id:
            msg = (
                f"LocalIntent owned by '{local_intent.robot_id}' does not belong to "
                f"robot '{local_state.robot_id}'."
            )
            raise AgentDecisionError(msg)

        if (
            local_intent.status is not IntentStatus.ACTIVE
            or local_state.availability is not RobotAvailability.NAVIGATING
            or local_intent.next_action is None
        ):
            return _build_decision_output(
                robot_id=local_state.robot_id,
                sim_tick=sim_tick,
                direction=MovementDirection.WAIT,
                target_cell=local_state.position,
            )

        direction = local_intent.next_action
        target_cell = local_state.position if direction is MovementDirection.WAIT else None
        return _build_decision_output(
            robot_id=local_state.robot_id,
            sim_tick=sim_tick,
            direction=direction,
            target_cell=target_cell,
        )


def _build_decision_output(
    *,
    robot_id: RobotId,
    sim_tick: int,
    direction: MovementDirection,
    target_cell: GridCoord | None,
) -> AgentDecisionOutput:
    try:
        action = ProposedAction(
            robot_id=robot_id,
            sim_tick=sim_tick,
            direction=direction,
            target_cell=target_cell,
        )
    except ValidationError as exc:
        msg = f"Failed to construct ProposedAction for robot '{robot_id}': {exc}"
        raise AgentDecisionError(msg) from exc
    return AgentDecisionOutput(proposed_action=action, outbound_messages=())
