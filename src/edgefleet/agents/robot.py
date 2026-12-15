"""Independent robot-agent abstraction and local decision-policy contracts (Roadmap 3.1)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol, TypeVar, runtime_checkable

from pydantic import ValidationError

from edgefleet.agents.intent import LocalIntent
from edgefleet.agents.perception import (
    LocalPerception,
    PerceptionConfig,
    PerceptionError,
    build_local_perception,
)
from edgefleet.domain.geometry import MovementDirection
from edgefleet.domain.identifiers import RobotId
from edgefleet.domain.messaging import MessageEnvelope
from edgefleet.domain.navigation import Path
from edgefleet.domain.robot import (
    RobotAvailability,
    RobotDefinition,
    RobotHealthStatus,
    RobotState,
)
from edgefleet.simulation.clock import ClockError, validate_strict_tick
from edgefleet.simulation.engine import (
    AgentDecisionOutput,
    DeliveredMessage,
    ProposedAction,
    WorldSnapshot,
)


class AgentError(Exception):
    """Base error raised for robot-agent configuration or decision-cycle failures."""


class AgentConfigurationError(AgentError, ValueError):
    """Raised when a ``RobotAgent`` cannot be configured with valid state or policy."""


class AgentDecisionError(AgentError, RuntimeError):
    """Raised when a robot-agent decision cycle receives invalid input or policy output."""


@runtime_checkable
class AgentDecisionPolicy(Protocol):
    """Local decision-policy boundary invoked by a ``RobotAgent`` during Stage 3.

    Policies receive only the agent's own ``local_state``, derived ``perception``,
    optional ``local_intent``, logical ``sim_tick``, and causally delivered
    ``inbox``. Policies must not receive the complete ``WorldSnapshot``,
    ``RuntimeWorldState``, ``SimulationEngine``, or sibling agent references.
    """

    def select_decision(
        self,
        *,
        local_state: RobotState,
        perception: LocalPerception,
        local_intent: LocalIntent | None,
        sim_tick: int,
        inbox: tuple[DeliveredMessage, ...],
    ) -> AgentDecisionOutput:
        """Compute one ``AgentDecisionOutput`` deterministically from local inputs only."""


class DefaultWaitPolicy:
    """Conservative default Stage 3 policy proposing a stationary ``WAIT`` action.

    Used before Phase 4+ path planning and Phase 7 task allocation are introduced:
    proposes holding the robot's current position for ``sim_tick`` without
    inventing destinations, paths, tasks, or outbound peer messages.
    """

    def select_decision(
        self,
        *,
        local_state: RobotState,
        perception: LocalPerception,
        local_intent: LocalIntent | None,
        sim_tick: int,
        inbox: tuple[DeliveredMessage, ...],
    ) -> AgentDecisionOutput:
        """Return a deterministic stationary ``WAIT`` decision at ``local_state.position``."""
        _ = (perception, local_intent, inbox)
        action = ProposedAction(
            robot_id=local_state.robot_id,
            sim_tick=sim_tick,
            direction=MovementDirection.WAIT,
            target_cell=local_state.position,
        )
        return AgentDecisionOutput(proposed_action=action, outbound_messages=())


_ExpectedT = TypeVar("_ExpectedT")


def _require_type(
    value: object,
    expected_type: type[_ExpectedT],
    *,
    error_cls: type[AgentError],
    message: str,
) -> _ExpectedT:
    """Validate runtime type cleanly for untyped callers without tripping mypy unreachable."""
    if not isinstance(value, expected_type):
        raise error_cls(message)
    return value


def _validate_policy_object(policy: object) -> AgentDecisionPolicy:
    if not isinstance(policy, AgentDecisionPolicy):
        msg = (
            "policy must implement AgentDecisionPolicy (select_decision), "
            f"got {type(policy).__name__}."
        )
        raise AgentConfigurationError(msg)
    return policy


def _clone_robot_state(raw_state: object) -> RobotState:
    """Create an isolated, Pydantic-validated ``RobotState`` snapshot copy."""
    initial_state = _require_type(
        raw_state,
        RobotState,
        error_cls=AgentConfigurationError,
        message=f"initial_state must be a RobotState instance, got {type(raw_state).__name__}.",
    )
    try:
        return RobotState.model_validate(initial_state.model_dump())
    except ValidationError as exc:
        msg = f"Invalid RobotState supplied to RobotAgent: {exc}"
        raise AgentConfigurationError(msg) from exc


def _clone_perception_config(raw_config: object) -> PerceptionConfig:
    if raw_config is None:
        return PerceptionConfig()
    cfg = _require_type(
        raw_config,
        PerceptionConfig,
        error_cls=AgentConfigurationError,
        message=(
            "perception_config must be a PerceptionConfig instance, "
            f"got {type(raw_config).__name__}."
        ),
    )
    try:
        return PerceptionConfig.model_validate(cfg.model_dump())
    except ValidationError as exc:
        msg = f"Invalid PerceptionConfig supplied to RobotAgent: {exc}"
        raise AgentConfigurationError(msg) from exc


def _validate_and_clone_intent(
    raw_intent: object,
    *,
    expected_robot_id: RobotId,
) -> LocalIntent:
    """Reconstruct a validated ``LocalIntent`` owned exclusively by ``expected_robot_id``."""
    intent = _require_type(
        raw_intent,
        LocalIntent,
        error_cls=AgentConfigurationError,
        message=f"local_intent must be a LocalIntent instance, got {type(raw_intent).__name__}.",
    )
    try:
        cloned = LocalIntent.model_validate(intent.model_dump())
    except ValidationError as exc:
        msg = f"Invalid LocalIntent supplied to RobotAgent '{expected_robot_id}': {exc}"
        raise AgentConfigurationError(msg) from exc
    if cloned.robot_id != expected_robot_id:
        msg = (
            f"RobotAgent '{expected_robot_id}' cannot accept LocalIntent owned by "
            f"'{cloned.robot_id}'."
        )
        raise AgentConfigurationError(msg)
    return cloned


class RobotAgent:
    """Independent robot agent owning isolated local state and executing Stage 3 decisions.

    Conforms to ``edgefleet.simulation.engine.AgentCycleParticipant`` without
    retaining references to ``SimulationEngine`` internals or sibling ``RobotAgent``
    instances (ADR-001, ADR-004, ADR-009).
    """

    def __init__(
        self,
        initial_state: RobotState,
        *,
        policy: AgentDecisionPolicy | None = None,
        perception_config: PerceptionConfig | None = None,
        initial_intent: LocalIntent | None = None,
    ) -> None:
        self._local_state: RobotState = _clone_robot_state(initial_state)
        self._robot_id: RobotId = self._local_state.robot_id

        resolved_policy = _validate_policy_object(DefaultWaitPolicy() if policy is None else policy)
        self._policy: AgentDecisionPolicy = resolved_policy
        self._perception_config: PerceptionConfig = _clone_perception_config(perception_config)
        self._local_intent: LocalIntent | None = (
            None
            if initial_intent is None
            else _validate_and_clone_intent(initial_intent, expected_robot_id=self._robot_id)
        )

    @classmethod
    def from_definition(
        cls,
        definition: RobotDefinition,
        *,
        policy: AgentDecisionPolicy | None = None,
        perception_config: PerceptionConfig | None = None,
        initial_intent: LocalIntent | None = None,
        initial_tick: int = 0,
    ) -> RobotAgent:
        """Construct a ``RobotAgent`` from a static ``RobotDefinition``."""
        validated_input = _require_type(
            definition,
            RobotDefinition,
            error_cls=AgentConfigurationError,
            message=(
                f"definition must be a RobotDefinition instance, got {type(definition).__name__}."
            ),
        )
        try:
            validated_tick = validate_strict_tick(initial_tick)
            defn = RobotDefinition.model_validate(validated_input.model_dump())
            state = RobotState(
                robot_id=defn.robot_id,
                position=defn.initial_position,
                footprint=defn.footprint,
                battery_level=defn.initial_battery,
                battery_capacity=defn.battery_capacity,
                health=RobotHealthStatus.HEALTHY,
                availability=RobotAvailability.IDLE,
                current_task_id=None,
                current_path=Path(),
                state_version=0,
                updated_at_tick=validated_tick,
            )
        except (ClockError, ValidationError) as exc:
            msg = f"Invalid RobotDefinition or initial_tick for RobotAgent: {exc}"
            raise AgentConfigurationError(msg) from exc
        return cls(
            state,
            policy=policy,
            perception_config=perception_config,
            initial_intent=initial_intent,
        )

    @property
    def robot_id(self) -> RobotId:
        """Return the unique ``RobotId`` owned by this agent."""
        return self._robot_id

    @property
    def local_state(self) -> RobotState:
        """Return this agent's isolated immutable ``RobotState`` snapshot."""
        return self._local_state

    @property
    def policy(self) -> AgentDecisionPolicy:
        """Return the local decision policy configured for this agent."""
        return self._policy

    @property
    def perception_config(self) -> PerceptionConfig:
        """Return this agent's immutable local perception configuration."""
        return self._perception_config

    @property
    def local_intent(self) -> LocalIntent | None:
        """Return this agent's isolated immutable ``LocalIntent``, or ``None`` if unset."""
        return self._local_intent

    def set_local_intent(self, intent: LocalIntent) -> LocalIntent:
        """Validate, isolate, and atomically replace this agent's current ``LocalIntent``."""
        validated = _validate_and_clone_intent(intent, expected_robot_id=self._robot_id)
        self._local_intent = validated
        return validated

    def clear_local_intent(self) -> None:
        """Explicitly clear this agent's current ``LocalIntent`` without mutating prior state."""
        self._local_intent = None

    def perceive(self, snapshot: WorldSnapshot) -> LocalPerception:
        """Construct this agent's isolated ``LocalPerception`` from ``snapshot``."""
        validated_snapshot = _require_type(
            snapshot,
            WorldSnapshot,
            error_cls=AgentDecisionError,
            message=(
                f"Robot '{self._robot_id}' expected WorldSnapshot in perceive(), "
                f"got {type(snapshot).__name__}."
            ),
        )
        try:
            return build_local_perception(
                observer_id=self._robot_id,
                observer_position=self._local_state.position,
                snapshot=validated_snapshot,
                config=self._perception_config,
            )
        except PerceptionError as exc:
            msg = (
                f"Local perception failed for robot '{self._robot_id}' at tick "
                f"{validated_snapshot.sim_tick}: {exc}"
            )
            raise AgentDecisionError(msg) from exc

    def decide(
        self,
        snapshot: WorldSnapshot,
        inbox: tuple[DeliveredMessage, ...] = (),
    ) -> AgentDecisionOutput:
        """Run one deterministic Stage 3 decision cycle for this robot agent.

        Delegates solely to the configured ``AgentDecisionPolicy`` with
        ``(local_state, perception, local_intent, sim_tick, inbox)`` and
        verifies that the returned ``AgentDecisionOutput`` is validly typed and
        scoped strictly to this agent and logical tick. Calculating a decision
        never mutates ``local_state`` or ``local_intent``.
        """
        validated_snapshot = _require_type(
            snapshot,
            WorldSnapshot,
            error_cls=AgentDecisionError,
            message=(
                f"Robot '{self._robot_id}' expected WorldSnapshot in decide(), "
                f"got {type(snapshot).__name__}."
            ),
        )

        try:
            sim_tick = validate_strict_tick(validated_snapshot.sim_tick)
        except ClockError as exc:
            msg = f"Robot '{self._robot_id}' received invalid snapshot sim_tick: {exc}"
            raise AgentDecisionError(msg) from exc

        normalized_inbox = self._validate_inbox(inbox, sim_tick=sim_tick)
        perception = self.perceive(validated_snapshot)

        try:
            raw_decision = self._policy.select_decision(
                local_state=self._local_state,
                perception=perception,
                local_intent=self._local_intent,
                sim_tick=sim_tick,
                inbox=normalized_inbox,
            )
        except AgentDecisionError:
            raise
        except Exception as exc:
            msg = f"Decision policy failed for robot '{self._robot_id}' at tick {sim_tick}: {exc}"
            raise AgentDecisionError(msg) from exc

        return self._validate_decision_output(raw_decision, sim_tick=sim_tick)

    def _validate_inbox(
        self,
        raw_inbox: object,
        *,
        sim_tick: int,
    ) -> tuple[DeliveredMessage, ...]:
        if isinstance(raw_inbox, (str, bytes)) or not isinstance(raw_inbox, Sequence):
            msg = (
                f"Robot '{self._robot_id}' expected sequence of DeliveredMessage at tick "
                f"{sim_tick}, got {type(raw_inbox).__name__}."
            )
            raise AgentDecisionError(msg)
        validated: list[DeliveredMessage] = []
        for index, item in enumerate(raw_inbox):
            message = _require_type(
                item,
                DeliveredMessage,
                error_cls=AgentDecisionError,
                message=(
                    f"Robot '{self._robot_id}' received non-DeliveredMessage item at inbox "
                    f"index {index}: {type(item).__name__}."
                ),
            )
            validated.append(message)
        return tuple(validated)

    def _validate_decision_output(
        self,
        decision: object,
        *,
        sim_tick: int,
    ) -> AgentDecisionOutput:
        if not isinstance(decision, AgentDecisionOutput):
            msg = (
                f"Robot '{self._robot_id}' policy must return AgentDecisionOutput, "
                f"got {type(decision).__name__}."
            )
            raise AgentDecisionError(msg)

        try:
            validated_output = AgentDecisionOutput.model_validate(decision.model_dump())
        except ValidationError as exc:
            msg = (
                f"Robot '{self._robot_id}' policy returned invalid AgentDecisionOutput at "
                f"tick {sim_tick}: {exc}"
            )
            raise AgentDecisionError(msg) from exc

        action = validated_output.proposed_action
        if action.robot_id != self._robot_id:
            msg = (
                f"Robot '{self._robot_id}' proposed action for mismatched robot_id "
                f"'{action.robot_id}'."
            )
            raise AgentDecisionError(msg)
        if action.sim_tick != sim_tick:
            msg = (
                f"Robot '{self._robot_id}' proposed action for tick {action.sim_tick}, "
                f"expected tick {sim_tick}."
            )
            raise AgentDecisionError(msg)

        for raw_envelope in validated_output.outbound_messages:
            envelope = _require_type(
                raw_envelope,
                MessageEnvelope,
                error_cls=AgentDecisionError,
                message=(
                    f"Robot '{self._robot_id}' outbound message must be MessageEnvelope, "
                    f"got {type(raw_envelope).__name__}."
                ),
            )
            if envelope.sender_id != self._robot_id:
                msg = (
                    f"Robot '{self._robot_id}' cannot emit outbound message with mismatched "
                    f"sender_id '{envelope.sender_id}'."
                )
                raise AgentDecisionError(msg)
            if envelope.sim_tick != sim_tick:
                msg = (
                    f"Robot '{self._robot_id}' cannot emit outbound message for tick "
                    f"{envelope.sim_tick} during tick {sim_tick}."
                )
                raise AgentDecisionError(msg)

        return validated_output
