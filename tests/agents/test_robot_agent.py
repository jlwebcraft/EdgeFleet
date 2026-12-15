"""Unit and SimulationEngine compatibility tests for RobotAgent (Roadmap 3.1)."""

from __future__ import annotations

from typing import Any, cast

import pytest
from pydantic import ValidationError

from edgefleet.agents import (
    AgentConfigurationError,
    AgentDecisionError,
    AgentDecisionPolicy,
    DefaultWaitPolicy,
    IntentStatus,
    LocalIntent,
    LocalPerception,
    LocalStateSnapshot,
    PerceptionConfig,
    RobotAgent,
)
from edgefleet.domain.events import EventCategory
from edgefleet.domain.geometry import GridCoord, MovementDirection
from edgefleet.domain.identifiers import (
    EventId,
    FrozenJsonField,
    FrozenJsonMap,
    MapId,
    MessageId,
    RobotId,
)
from edgefleet.domain.messaging import MessageEnvelope, MessageType
from edgefleet.domain.navigation import Path
from edgefleet.domain.robot import (
    RobotAvailability,
    RobotDefinition,
    RobotHealthStatus,
    RobotState,
)
from edgefleet.domain.warehouse import Cell, CellKind, WarehouseMap
from edgefleet.simulation import (
    AgentCycleParticipant,
    AgentDecisionOutput,
    AppliedTickOutcome,
    DeliveredMessage,
    EventDraft,
    ProposalValidationReport,
    ProposedAction,
    RuntimeWorldSnapshot,
    SimulationEngine,
    SimulationStage,
    SimulationStepError,
    WorldSnapshot,
)


def _make_robot_state(
    robot_id: str = "robot-1",
    *,
    x: int = 1,
    y: int = 2,
    battery_level: float = 95.0,
    updated_at_tick: int = 0,
) -> RobotState:
    return RobotState(
        robot_id=RobotId(robot_id),
        position=GridCoord(x=x, y=y),
        battery_level=battery_level,
        battery_capacity=100.0,
        health=RobotHealthStatus.HEALTHY,
        availability=RobotAvailability.IDLE,
        current_task_id=None,
        current_path=Path(),
        state_version=0,
        updated_at_tick=updated_at_tick,
    )


def _make_world_map(width: int = 6, height: int = 5) -> WarehouseMap:
    cells = tuple(
        Cell(coord=GridCoord(x=x, y=y), kind=CellKind.TRAVERSABLE)
        for y in range(height)
        for x in range(width)
    )
    return WarehouseMap(map_id=MapId("agent-test-map"), width=width, height=height, cells=cells)


def _make_world_snapshot(
    *,
    sim_tick: int = 0,
    robots: tuple[RobotState, ...] = (),
    width: int = 6,
    height: int = 5,
) -> WorldSnapshot:
    runtime = RuntimeWorldSnapshot(
        sim_tick=sim_tick,
        warehouse_map=_make_world_map(width=width, height=height),
        robots=robots,
    )
    return WorldSnapshot(sim_tick=sim_tick, state=runtime.to_json_state())


def _make_delivered_message(
    *,
    sender_id: str = "robot-2",
    recipient_id: str = "robot-1",
    sent_tick: int = 0,
    deliver_tick: int = 1,
    seq: int = 0,
) -> DeliveredMessage:
    return DeliveredMessage(
        recipient_id=RobotId(recipient_id),
        deliver_tick=deliver_tick,
        envelope=MessageEnvelope(
            message_id=MessageId(f"msg-{sender_id}-{sent_tick}-{seq}"),
            sender_id=RobotId(sender_id),
            sim_tick=sent_tick,
            sequence_number=seq,
            expires_at_tick=sent_tick + 5,
            message_type=MessageType.STATE,
            payload={"x": 0, "y": 0},
        ),
    )


def test_construction_identity_and_isolated_state_ownership() -> None:
    initial_state = _make_robot_state("robot-alpha", x=3, y=4)

    agent_a = RobotAgent(initial_state)
    agent_b = RobotAgent(initial_state)

    assert agent_a.robot_id == RobotId("robot-alpha")
    assert isinstance(agent_a.policy, DefaultWaitPolicy)
    assert agent_a.local_state == initial_state
    # Each agent must own its own validated RobotState instance rather than sharing references.
    assert agent_a.local_state is not initial_state
    assert agent_b.local_state is not initial_state
    assert agent_a.local_state is not agent_b.local_state
    assert agent_a.local_state.position is not initial_state.position
    assert agent_a.local_state.current_path is not initial_state.current_path

    # Pydantic frozen model guarantees caller cannot mutate agent_a's state.
    with pytest.raises(ValidationError):
        cast(Any, agent_a.local_state).position = GridCoord(x=0, y=0)

    defn = RobotDefinition(
        robot_id=RobotId("robot-beta"),
        initial_position=GridCoord(x=2, y=1),
        initial_battery=80.0,
        battery_capacity=100.0,
    )
    from_defn = RobotAgent.from_definition(defn, initial_tick=3)
    assert from_defn.robot_id == RobotId("robot-beta")
    assert from_defn.local_state.position == GridCoord(x=2, y=1)
    assert from_defn.local_state.battery_level == 80.0
    assert from_defn.local_state.availability is RobotAvailability.IDLE
    assert from_defn.local_state.updated_at_tick == 3


def test_invalid_agent_construction_rejected() -> None:
    valid_state = _make_robot_state()

    with pytest.raises(AgentConfigurationError):
        RobotAgent(cast(Any, {"robot_id": "robot-1"}))

    corrupted_state = RobotState.model_construct(
        robot_id=RobotId("robot-1"),
        position=GridCoord(x=0, y=0),
        battery_level=150.0,
        battery_capacity=100.0,
        health=RobotHealthStatus.HEALTHY,
        availability=RobotAvailability.IDLE,
        current_task_id=None,
        current_path=Path(),
        state_version=0,
        updated_at_tick=0,
    )
    with pytest.raises(AgentConfigurationError):
        RobotAgent(corrupted_state)

    with pytest.raises(AgentConfigurationError):
        RobotAgent(valid_state, policy=cast(Any, object()))

    with pytest.raises(AgentConfigurationError):
        RobotAgent(valid_state, perception_config=cast(Any, {"radius": 2}))

    with pytest.raises(AgentConfigurationError):
        RobotAgent.from_definition(cast(Any, "not-a-definition"))

    valid_defn = RobotDefinition(
        robot_id=RobotId("robot-def"),
        initial_position=GridCoord(x=0, y=0),
    )
    with pytest.raises(AgentConfigurationError):
        RobotAgent.from_definition(valid_defn, initial_tick=-1)


def test_default_wait_policy_decision_cycle() -> None:
    state = _make_robot_state("robot-wait", x=4, y=2, updated_at_tick=5)
    agent = RobotAgent(state)
    snapshot = _make_world_snapshot(sim_tick=5, robots=(state,))
    msg = _make_delivered_message(recipient_id="robot-wait", sent_tick=4, deliver_tick=5)

    output = agent.decide(snapshot, (msg,))

    assert isinstance(output, AgentDecisionOutput)
    assert output.proposed_action.robot_id == RobotId("robot-wait")
    assert output.proposed_action.sim_tick == 5
    assert output.proposed_action.direction is MovementDirection.WAIT
    assert output.proposed_action.target_cell == GridCoord(x=4, y=2)
    assert output.proposed_action.task_id is None
    assert output.outbound_messages == ()
    assert agent.local_state == state


def test_custom_policy_boundary_receives_only_local_inputs() -> None:
    captured_calls: list[dict[str, object]] = []

    class _RecordingPolicy:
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
            captured_calls.append(
                {
                    "local_state": local_state,
                    "perception": perception,
                    "local_intent": local_intent,
                    "local_state_snapshot": local_state_snapshot,
                    "sim_tick": sim_tick,
                    "inbox": inbox,
                }
            )
            action = ProposedAction(
                robot_id=local_state.robot_id,
                sim_tick=sim_tick,
                direction=MovementDirection.WAIT,
                target_cell=local_state.position,
                metadata=FrozenJsonMap({"inbox_count": len(inbox)}),
            )
            outbound = (
                MessageEnvelope(
                    message_id=MessageId(f"ack-{local_state.robot_id}-{sim_tick}"),
                    sender_id=local_state.robot_id,
                    sim_tick=sim_tick,
                    sequence_number=sim_tick,
                    expires_at_tick=sim_tick + 2,
                    message_type=MessageType.HEARTBEAT,
                    payload={"alive": True},
                ),
            )
            return AgentDecisionOutput(proposed_action=action, outbound_messages=outbound)

    policy = _RecordingPolicy()
    assert isinstance(policy, AgentDecisionPolicy)

    own_state = _make_robot_state("robot-custom", x=2, y=3, updated_at_tick=3)
    far_state = _make_robot_state("robot-far", x=5, y=4, updated_at_tick=3)
    agent = RobotAgent(own_state, policy=policy, perception_config=PerceptionConfig(radius=2))
    snapshot = _make_world_snapshot(sim_tick=3, robots=(own_state, far_state))
    msg = _make_delivered_message(
        sender_id="robot-peer",
        recipient_id="robot-custom",
        sent_tick=2,
        deliver_tick=3,
    )

    decision = agent.decide(snapshot, (msg,))

    assert len(captured_calls) == 1
    call = captured_calls[0]
    assert set(call.keys()) == {
        "local_state",
        "perception",
        "local_intent",
        "local_state_snapshot",
        "sim_tick",
        "inbox",
    }
    assert call["local_state"] == agent.local_state
    assert isinstance(call["perception"], LocalPerception)
    assert call["perception"].observer_id == RobotId("robot-custom")
    assert call["perception"].nearby_robots == ()
    assert call["local_intent"] is None
    assert isinstance(call["local_state_snapshot"], LocalStateSnapshot)
    assert call["local_state_snapshot"].robot_id == RobotId("robot-custom")
    assert call["sim_tick"] == 3
    assert call["inbox"] == (msg,)
    # WorldSnapshot was never forwarded to the local policy.
    assert snapshot not in call.values()
    assert decision.proposed_action.metadata["inbox_count"] == 1
    assert len(decision.outbound_messages) == 1
    assert decision.outbound_messages[0].sender_id == RobotId("robot-custom")


def test_decision_output_and_runtime_input_validation() -> None:
    state = _make_robot_state("robot-1", x=1, y=1, updated_at_tick=4)
    snapshot = _make_world_snapshot(sim_tick=4, robots=(state,))

    class _StaticReturnPolicy:
        def __init__(self, result: object) -> None:
            self._result = result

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
            _ = (local_state, perception, local_intent, local_state_snapshot, sim_tick, inbox)
            return cast(AgentDecisionOutput, self._result)

    # 1. Wrong type returned by policy
    bad_type_agent = RobotAgent(state, policy=_StaticReturnPolicy("not-an-output"))
    with pytest.raises(AgentDecisionError, match="must return AgentDecisionOutput"):
        bad_type_agent.decide(snapshot, ())

    # 2. Mismatched robot_id
    wrong_robot_decision = AgentDecisionOutput(
        proposed_action=ProposedAction(
            robot_id=RobotId("robot-2"),
            sim_tick=4,
            direction=MovementDirection.WAIT,
            target_cell=GridCoord(x=1, y=1),
        )
    )
    wrong_robot_agent = RobotAgent(state, policy=_StaticReturnPolicy(wrong_robot_decision))
    with pytest.raises(AgentDecisionError, match="mismatched robot_id"):
        wrong_robot_agent.decide(snapshot, ())

    # 3. Mismatched sim_tick
    wrong_tick_decision = AgentDecisionOutput(
        proposed_action=ProposedAction(
            robot_id=RobotId("robot-1"),
            sim_tick=5,
            direction=MovementDirection.WAIT,
            target_cell=GridCoord(x=1, y=1),
        )
    )
    wrong_tick_agent = RobotAgent(state, policy=_StaticReturnPolicy(wrong_tick_decision))
    with pytest.raises(AgentDecisionError, match="expected tick 4"):
        wrong_tick_agent.decide(snapshot, ())

    # 4. Spoofed outbound sender_id
    spoof_outbound_decision = AgentDecisionOutput(
        proposed_action=ProposedAction(
            robot_id=RobotId("robot-1"),
            sim_tick=4,
            direction=MovementDirection.WAIT,
            target_cell=GridCoord(x=1, y=1),
        ),
        outbound_messages=(
            MessageEnvelope(
                message_id=MessageId("msg-spoof"),
                sender_id=RobotId("robot-2"),
                sim_tick=4,
                sequence_number=0,
                expires_at_tick=6,
                message_type=MessageType.STATE,
                payload={},
            ),
        ),
    )
    spoof_agent = RobotAgent(state, policy=_StaticReturnPolicy(spoof_outbound_decision))
    with pytest.raises(AgentDecisionError, match="mismatched sender_id"):
        spoof_agent.decide(snapshot, ())

    # 5. Unvalidated model_construct output is caught cleanly
    unvalidated = AgentDecisionOutput.model_construct(
        proposed_action=ProposedAction.model_construct(
            robot_id=RobotId("robot-1"),
            sim_tick=-5,
            direction=MovementDirection.WAIT,
            target_cell=GridCoord(x=1, y=1),
        ),
        outbound_messages=(),
    )
    corrupt_agent = RobotAgent(state, policy=_StaticReturnPolicy(unvalidated))
    with pytest.raises(AgentDecisionError, match="invalid AgentDecisionOutput"):
        corrupt_agent.decide(snapshot, ())

    # 6. Policy exception wrapped cleanly with robot context
    class _ExplodingPolicy:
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
            _ = (local_state, perception, local_intent, local_state_snapshot, sim_tick, inbox)
            raise RuntimeError("boom")

    exploding_agent = RobotAgent(state, policy=_ExplodingPolicy())
    with pytest.raises(AgentDecisionError, match=r"robot-1.*tick 4.*boom"):
        exploding_agent.decide(snapshot, ())

    # 7. Invalid snapshot / inbox passed to decide()
    default_agent = RobotAgent(state)
    with pytest.raises(AgentDecisionError, match="expected WorldSnapshot"):
        default_agent.decide(cast(Any, {"sim_tick": 4}), ())
    with pytest.raises(AgentDecisionError, match="non-DeliveredMessage"):
        default_agent.decide(snapshot, cast(Any, ["bad-msg"]))


def test_determinism_and_no_side_effect_mutation() -> None:
    state = _make_robot_state("robot-det", x=2, y=2, battery_level=77.5, updated_at_tick=9)
    snapshot_before = state.model_dump()
    agent = RobotAgent(state)
    snap = _make_world_snapshot(sim_tick=9, robots=(state,))
    inbox = (_make_delivered_message(recipient_id="robot-det", sent_tick=8, deliver_tick=9),)

    first = agent.decide(snap, inbox)
    second = agent.decide(snap, inbox)

    assert first == second
    assert agent.local_state.model_dump() == snapshot_before


class _StubWorldAdapter:
    """Minimal Stage 1/2/4/5 adapter for testing RobotAgent inside SimulationEngine."""

    def __init__(self, robot_states: tuple[RobotState, ...]) -> None:
        self.robot_states = robot_states
        self.warehouse_map = _make_world_map()
        self.applied_batches: list[tuple[int, tuple[ProposedAction, ...]]] = []
        self.queued_outbound: list[MessageEnvelope] = []

    def capture_world_state(self, tick: int) -> FrozenJsonField:
        runtime = RuntimeWorldSnapshot(
            sim_tick=tick,
            warehouse_map=self.warehouse_map,
            robots=self.robot_states,
        )
        return runtime.to_json_state()

    def deliver_messages(
        self,
        tick: int,
        registered_robots: tuple[RobotId, ...],
    ) -> tuple[DeliveredMessage, ...]:
        _ = registered_robots
        if tick == 0:
            return ()
        delivered = [
            DeliveredMessage(
                recipient_id=RobotId("robot-1"),
                deliver_tick=tick,
                envelope=env,
            )
            for env in self.queued_outbound
            if env.sim_tick + 1 == tick
        ]
        return tuple(delivered)

    def validate_proposals(
        self,
        tick: int,
        snapshot: WorldSnapshot,
        proposals: tuple[ProposedAction, ...],
    ) -> ProposalValidationReport:
        _ = (tick, snapshot)
        return ProposalValidationReport(accepted_actions=proposals, rejected_actions=())

    def apply_tick(
        self,
        tick: int,
        accepted_actions: tuple[ProposedAction, ...],
        outbound_messages: tuple[MessageEnvelope, ...],
    ) -> AppliedTickOutcome:
        self.applied_batches.append((tick, accepted_actions))
        self.queued_outbound.extend(outbound_messages)
        events = tuple(
            EventDraft(
                event_id=EventId(f"evt-wait-{tick}-{act.robot_id}"),
                category=EventCategory.ROBOT_WAITED,
                entity_id=act.robot_id,
                data={"tick": tick, "x": act.target_cell.x if act.target_cell else -1},
            )
            for act in accepted_actions
        )
        return AppliedTickOutcome(events=events)


def test_simulation_engine_compatibility_with_multiple_independent_agents() -> None:
    s3 = _make_robot_state("robot-3", x=3, y=0)
    s1 = _make_robot_state("robot-1", x=0, y=0)
    s2 = _make_robot_state("robot-2", x=1, y=2)
    agents = [RobotAgent(s3), RobotAgent(s1), RobotAgent(s2)]
    for agent in agents:
        assert isinstance(agent, AgentCycleParticipant)

    adapter = _StubWorldAdapter((s1, s2, s3))
    engine = SimulationEngine(
        world_provider=adapter,
        proposal_validator=adapter,
        state_applicator=adapter,
        message_deliverer=adapter,
        agents=agents,
    )

    assert engine.registered_robot_ids == (
        RobotId("robot-1"),
        RobotId("robot-2"),
        RobotId("robot-3"),
    )

    step0 = engine.step()
    step1 = engine.step()

    assert step0.executed_tick == 0
    assert step0.resulting_tick == 1
    assert step1.executed_tick == 1
    assert step1.resulting_tick == 2
    assert step0.stage_trace == (
        SimulationStage.EVENT_INJECTION,
        SimulationStage.MESSAGE_DELIVERY,
        SimulationStage.AGENT_DECISIONS,
        SimulationStage.PROPOSAL_VALIDATION,
        SimulationStage.ATOMIC_APPLICATION,
        SimulationStage.EVENT_EMISSION,
    )
    assert [a.robot_id for a in step0.validation_report.accepted_actions] == [
        RobotId("robot-1"),
        RobotId("robot-2"),
        RobotId("robot-3"),
    ]
    assert all(
        a.direction is MovementDirection.WAIT for a in step1.validation_report.accepted_actions
    )
    assert len(adapter.applied_batches) == 2

    # Custom policy emitting an outbound message at tick 0 is delivered to target inbox at tick 1.
    observed_inboxes: list[tuple[int, tuple[DeliveredMessage, ...]]] = []

    class _PingSenderPolicy:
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
            _ = (perception, local_intent, local_state_snapshot)
            outbound: tuple[MessageEnvelope, ...] = ()
            if sim_tick == 0:
                outbound = (
                    MessageEnvelope(
                        message_id=MessageId(f"ping-{local_state.robot_id}-{sim_tick}"),
                        sender_id=local_state.robot_id,
                        sim_tick=sim_tick,
                        sequence_number=0,
                        expires_at_tick=sim_tick + 3,
                        message_type=MessageType.HEARTBEAT,
                        payload={"ping": True},
                    ),
                )
            return AgentDecisionOutput(
                proposed_action=ProposedAction(
                    robot_id=local_state.robot_id,
                    sim_tick=sim_tick,
                    direction=MovementDirection.WAIT,
                    target_cell=local_state.position,
                ),
                outbound_messages=outbound,
            )

    class _InboxObserverPolicy:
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
            observed_inboxes.append((sim_tick, inbox))
            return DefaultWaitPolicy().select_decision(
                local_state=local_state,
                perception=perception,
                local_intent=local_intent,
                local_state_snapshot=local_state_snapshot,
                sim_tick=sim_tick,
                inbox=inbox,
            )

    p1 = _make_robot_state("robot-1", x=0, y=0)
    p2 = _make_robot_state("robot-2", x=1, y=0)
    msg_adapter = _StubWorldAdapter((p1, p2))
    msg_engine = SimulationEngine(
        world_provider=msg_adapter,
        proposal_validator=msg_adapter,
        state_applicator=msg_adapter,
        message_deliverer=msg_adapter,
        agents=[
            RobotAgent(p1, policy=_InboxObserverPolicy()),
            RobotAgent(p2, policy=_PingSenderPolicy()),
        ],
    )
    msg_step0 = msg_engine.step()
    msg_step1 = msg_engine.step()
    assert msg_step0.delivered_message_count == 0
    assert msg_step1.delivered_message_count == 1
    assert observed_inboxes[0] == (0, ())
    assert observed_inboxes[1][0] == 1
    assert len(observed_inboxes[1][1]) == 1
    assert observed_inboxes[1][1][0].envelope.sender_id == RobotId("robot-2")

    # Engine cleanly converts agent-side policy failures into SimulationStepError at Stage 3.
    class _FailingPolicy:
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
            _ = (local_state, perception, local_intent, local_state_snapshot, sim_tick, inbox)
            raise ValueError("policy fault")

    bad_state = _make_robot_state("robot-bad", x=0, y=0)
    bad_adapter = _StubWorldAdapter((bad_state,))
    failing_engine = SimulationEngine(
        world_provider=bad_adapter,
        proposal_validator=bad_adapter,
        state_applicator=bad_adapter,
        agents=[RobotAgent(bad_state, policy=_FailingPolicy())],
    )
    with pytest.raises(SimulationStepError) as exc_info:
        failing_engine.step()
    assert exc_info.value.stage is SimulationStage.AGENT_DECISIONS


def test_robot_agent_local_intent_ownership_and_policy_integration() -> None:
    s1 = _make_robot_state("robot-a", x=1, y=1, updated_at_tick=2)
    s2 = _make_robot_state("robot-a", x=1, y=1, updated_at_tick=2)

    # 1. Newly created agent defaults to None local_intent.
    agent_default = RobotAgent(s1)
    assert agent_default.local_intent is None

    # 2. Agent accepts and clones its own valid LocalIntent independently.
    intent_v0 = LocalIntent(
        robot_id=RobotId("robot-a"),
        goal=GridCoord(x=2, y=1),
        next_action=MovementDirection.EAST,
        planned_route=Path(waypoints=(GridCoord(x=1, y=1), GridCoord(x=2, y=1)), total_cost=1.0),
        priority=3,
        status=IntentStatus.ACTIVE,
        created_at_tick=1,
        updated_at_tick=2,
        intent_version=0,
    )
    agent_1 = RobotAgent(s1, initial_intent=intent_v0)
    agent_2 = RobotAgent(s2, initial_intent=intent_v0)
    assert agent_1.local_intent == intent_v0
    assert agent_1.local_intent is not intent_v0
    assert agent_2.local_intent is not intent_v0
    assert agent_1.local_intent is not agent_2.local_intent

    # 3. Foreign robot_id or unvalidated model_construct intents rejected cleanly.
    foreign_intent = LocalIntent(robot_id=RobotId("robot-b"), goal=GridCoord(x=2, y=1))
    with pytest.raises(AgentConfigurationError, match="cannot accept LocalIntent owned by"):
        RobotAgent(s1, initial_intent=foreign_intent)

    # 4. Invalid replacement preserves existing valid local_intent unchanged.
    prior_intent = agent_1.local_intent
    assert prior_intent is not None
    with pytest.raises(AgentConfigurationError):
        agent_1.set_local_intent(foreign_intent)
    assert agent_1.local_intent is prior_intent

    corrupt_intent = LocalIntent.model_construct(
        robot_id=RobotId("robot-a"),
        goal=GridCoord(x=2, y=1),
        priority=-10,
    )
    with pytest.raises(AgentConfigurationError, match="Invalid LocalIntent"):
        agent_1.set_local_intent(corrupt_intent)
    assert agent_1.local_intent is prior_intent

    # 5. Valid replacement clones safely without mutating previous LocalIntent instance.
    intent_v1 = prior_intent.with_updates(
        status=IntentStatus.BLOCKED,
        next_action=MovementDirection.WAIT,
        planned_route=Path(),
        updated_at_tick=4,
        intent_version=1,
    )
    stored = agent_1.set_local_intent(intent_v1)
    assert stored == intent_v1
    assert stored is not intent_v1
    assert agent_1.local_intent is stored
    assert prior_intent.status is IntentStatus.ACTIVE
    assert prior_intent.intent_version == 0

    # 6. Policy inspects read-only local_intent cleanly while DefaultWaitPolicy preserves WAIT.
    observed_intents: list[LocalIntent | None] = []

    class _IntentInspectingPolicy:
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
            _ = (perception, local_state_snapshot, inbox)
            observed_intents.append(local_intent)
            intent_priority = local_intent.priority if local_intent is not None else -1
            return AgentDecisionOutput(
                proposed_action=ProposedAction(
                    robot_id=local_state.robot_id,
                    sim_tick=sim_tick,
                    direction=MovementDirection.WAIT,
                    target_cell=local_state.position,
                    metadata=FrozenJsonMap({"intent_priority": intent_priority}),
                )
            )

    policy_agent = RobotAgent(s1, policy=_IntentInspectingPolicy(), initial_intent=intent_v0)
    snap = _make_world_snapshot(sim_tick=2, robots=(s1,))
    out_a = policy_agent.decide(snap, ())
    out_b = policy_agent.decide(snap, ())
    assert out_a == out_b
    assert out_a.proposed_action.metadata["intent_priority"] == 3
    assert observed_intents == [intent_v0, intent_v0]
    assert policy_agent.local_intent == intent_v0

    # DefaultWaitPolicy preserves stationary WAIT without creating or mutating local_intent.
    default_with_intent = RobotAgent(s1, initial_intent=intent_v0)
    default_out = default_with_intent.decide(snap, ())
    assert default_out.proposed_action.direction is MovementDirection.WAIT
    assert default_out.proposed_action.target_cell == s1.position
    assert default_with_intent.local_intent == intent_v0

    # 7. Clearing intent works deterministically and keeps policy input as None.
    policy_agent.clear_local_intent()
    cleared_intent: LocalIntent | None = policy_agent.local_intent
    assert cleared_intent is None
    out_cleared = policy_agent.decide(snap, ())
    assert out_cleared.proposed_action.metadata["intent_priority"] == -1
    assert observed_intents[-1] is None
