"""Unit tests for SimulationEngine six-stage execution, isolation, and failures."""

from __future__ import annotations

import random

import pytest
from pydantic import ValidationError

from edgefleet.domain.events import EventCategory
from edgefleet.domain.geometry import GridCoord, MovementDirection
from edgefleet.domain.identifiers import (
    EventId,
    FrozenJsonField,
    MessageId,
    RobotId,
)
from edgefleet.domain.messaging import MessageEnvelope, MessageType
from edgefleet.domain.timing import SimulationTimeContract
from edgefleet.simulation import (
    AgentCycleParticipant,
    AgentDecisionOutput,
    AppliedTickOutcome,
    DeliveredMessage,
    EngineConfigurationError,
    EngineStateError,
    EventDraft,
    ProposalValidationReport,
    ProposedAction,
    RejectedAction,
    ScheduledEvent,
    SimulationEngine,
    SimulationStage,
    SimulationStepError,
    StepResult,
    WorldSnapshot,
)


class _RecordingWorld:
    def __init__(self, trace: list[str], *, fail_apply: bool = False) -> None:
        self.trace = trace
        self.fail_apply = fail_apply
        self.tick_count = 0
        self.applied_history: list[tuple[int, tuple[ProposedAction, ...]]] = []
        self.injected_records: list[tuple[int, tuple[ScheduledEvent, ...]]] = []
        self.outbound_records: list[tuple[int, tuple[MessageEnvelope, ...]]] = []

    def inject_events(
        self, tick: int, events: tuple[ScheduledEvent, ...]
    ) -> tuple[EventDraft, ...]:
        self.trace.append(f"stage1:inject:{tick}")
        self.injected_records.append((tick, events))
        return tuple(
            EventDraft(
                event_id=ev.event_id,
                category=ev.category,
                entity_id=ev.entity_id,
                data=ev.payload,
            )
            for ev in events
        )

    def capture_world_state(self, tick: int) -> FrozenJsonField:
        self.trace.append(f"snapshot:{tick}")
        return {"committed_ticks": self.tick_count, "observed_tick": tick}

    def apply_tick(
        self,
        tick: int,
        accepted_actions: tuple[ProposedAction, ...],
        outbound_messages: tuple[MessageEnvelope, ...],
    ) -> AppliedTickOutcome:
        self.trace.append(f"stage5:apply:{tick}")
        if self.fail_apply:
            raise RuntimeError("simulated disk/state failure")
        self.tick_count += 1
        self.applied_history.append((tick, accepted_actions))
        self.outbound_records.append((tick, outbound_messages))
        drafts = tuple(
            EventDraft(
                event_id=EventId(f"evt-move-{tick}-{act.robot_id}"),
                category=(
                    EventCategory.ROBOT_WAITED
                    if act.direction is MovementDirection.WAIT
                    else EventCategory.ROBOT_MOVED
                ),
                entity_id=act.robot_id,
                data={"direction": act.direction.value},
            )
            for act in accepted_actions
        )
        return AppliedTickOutcome(events=drafts)


class _RecordingDeliverer:
    def __init__(
        self,
        trace: list[str],
        messages: list[DeliveredMessage] | None = None,
        *,
        fail: bool = False,
    ) -> None:
        self.trace = trace
        self.messages = messages or []
        self.fail = fail

    def deliver_messages(
        self,
        tick: int,
        registered_robots: tuple[RobotId, ...],
    ) -> tuple[DeliveredMessage, ...]:
        self.trace.append(f"stage2:deliver:{tick}")
        if self.fail:
            raise RuntimeError("delivery failure")
        return tuple(
            msg for msg in self.messages if msg.deliver_tick == tick or msg.deliver_tick < tick
        )


class _RecordingAgent:
    def __init__(
        self,
        robot_id: RobotId,
        trace: list[str],
        *,
        direction: MovementDirection = MovementDirection.EAST,
        raise_err: bool = False,
        spoof_id: RobotId | None = None,
    ) -> None:
        self._robot_id = robot_id
        self.trace = trace
        self.direction = direction
        self.raise_err = raise_err
        self.spoof_id = spoof_id
        self.observed_snapshots: list[WorldSnapshot] = []
        self.observed_inboxes: list[tuple[DeliveredMessage, ...]] = []

    @property
    def robot_id(self) -> RobotId:
        return self._robot_id

    def decide(
        self,
        snapshot: WorldSnapshot,
        inbox: tuple[DeliveredMessage, ...],
    ) -> AgentDecisionOutput:
        self.trace.append(f"stage3:decide:{self._robot_id}")
        self.observed_snapshots.append(snapshot)
        self.observed_inboxes.append(inbox)
        if self.raise_err:
            raise ValueError("agent cycle crashed")
        target = self.spoof_id or self._robot_id
        action = ProposedAction(
            robot_id=target,
            sim_tick=snapshot.sim_tick,
            direction=self.direction,
            target_cell=GridCoord(x=1, y=0)
            if self.direction is not MovementDirection.WAIT
            else GridCoord(x=0, y=0),
        )
        outbound = (
            MessageEnvelope(
                message_id=MessageId(f"msg-{self._robot_id}-{snapshot.sim_tick}"),
                sender_id=self._robot_id,
                sim_tick=snapshot.sim_tick,
                sequence_number=snapshot.sim_tick,
                expires_at_tick=snapshot.sim_tick + 3,
                message_type=MessageType.INTENT,
                payload={"dir": self.direction.value},
            ),
        )
        return AgentDecisionOutput(proposed_action=action, outbound_messages=outbound)


class _RejectSecondValidator:
    def __init__(self, trace: list[str], *, reject_robot: RobotId | None = None) -> None:
        self.trace = trace
        self.reject_robot = reject_robot
        self.seen_proposals: list[tuple[ProposedAction, ...]] = []

    def validate_proposals(
        self,
        tick: int,
        snapshot: WorldSnapshot,
        proposals: tuple[ProposedAction, ...],
    ) -> ProposalValidationReport:
        self.trace.append(f"stage4:validate:{tick}")
        self.seen_proposals.append(proposals)
        accepted: list[ProposedAction] = []
        rejected: list[RejectedAction] = []
        events: list[EventDraft] = []
        for prop in proposals:
            if self.reject_robot is not None and prop.robot_id == self.reject_robot:
                rejected.append(RejectedAction(action=prop, reason="collision invariant violation"))
                events.append(
                    EventDraft(
                        event_id=EventId(f"evt-reject-{tick}-{prop.robot_id}"),
                        category=EventCategory.ACTION_REJECTED,
                        entity_id=prop.robot_id,
                        data={"reason": "collision"},
                    )
                )
            else:
                accepted.append(prop)
        return ProposalValidationReport(
            accepted_actions=tuple(accepted),
            rejected_actions=tuple(rejected),
            validation_events=tuple(events),
        )


class _RecordingTelemetry:
    def __init__(self, trace: list[str], *, fail: bool = False) -> None:
        self.trace = trace
        self.fail = fail
        self.published: list[StepResult] = []

    def publish_step(self, result: StepResult) -> None:
        self.trace.append(f"telemetry:{result.executed_tick}")
        if self.fail:
            raise ConnectionError("MQTT broker offline")
        self.published.append(result)


def test_six_stage_pipeline_order_agent_sorting_and_snapshot_isolation() -> None:
    trace: list[str] = []
    world = _RecordingWorld(trace)
    deliverer = _RecordingDeliverer(trace)
    # Register deliberately out of sorted RobotId order.
    r2 = _RecordingAgent(RobotId("robot-02"), trace, direction=MovementDirection.WAIT)
    r1 = _RecordingAgent(RobotId("robot-01"), trace, direction=MovementDirection.EAST)
    validator = _RejectSecondValidator(trace, reject_robot=RobotId("robot-02"))
    telemetry = _RecordingTelemetry(trace)

    engine = SimulationEngine(
        world_provider=world,
        proposal_validator=validator,
        state_applicator=world,
        agents=(r2, r1),
        event_injector=world,
        message_deliverer=deliverer,
        telemetry_observer=telemetry,
        time_contract=SimulationTimeContract(tick_duration_s=1.0),
    )

    assert engine.current_tick == 0
    assert engine.registered_robot_ids == (RobotId("robot-01"), RobotId("robot-02"))

    engine.schedule_event(
        ScheduledEvent(
            event_id=EventId("evt-ext-0"),
            scheduled_tick=0,
            category=EventCategory.TASK_UPDATED,
            entity_id="task-01",
            payload={"action": "created"},
        )
    )

    result = engine.step()
    assert result.executed_tick == 0
    assert result.resulting_tick == 1
    assert engine.current_tick == 1
    assert engine.elapsed_seconds == 1.0
    assert result.telemetry_ok is True
    assert result.stage_trace == (
        SimulationStage.EVENT_INJECTION,
        SimulationStage.MESSAGE_DELIVERY,
        SimulationStage.AGENT_DECISIONS,
        SimulationStage.PROPOSAL_VALIDATION,
        SimulationStage.ATOMIC_APPLICATION,
        SimulationStage.EVENT_EMISSION,
        SimulationStage.TELEMETRY_EMISSION,
    )

    # Exact runtime trace ordering including sorted RobotId order (robot-01 before robot-02).
    assert trace == [
        "stage1:inject:0",
        "snapshot:0",
        "stage2:deliver:0",
        "stage3:decide:robot-01",
        "stage3:decide:robot-02",
        "stage4:validate:0",
        "stage5:apply:0",
        "telemetry:0",
    ]

    # Both agents saw the identical frozen snapshot, and snapshot state cannot be mutated.
    assert r1.observed_snapshots[0] is r2.observed_snapshots[0]
    with pytest.raises(TypeError):
        r1.observed_snapshots[0].state["tamper"] = True  # type: ignore[index]

    # Validator saw all proposals; only accepted actions were applied.
    assert [p.robot_id for p in validator.seen_proposals[0]] == [
        RobotId("robot-01"),
        RobotId("robot-02"),
    ]
    assert [a.robot_id for a in world.applied_history[0][1]] == [RobotId("robot-01")]
    assert [r.action.robot_id for r in result.validation_report.rejected_actions] == [
        RobotId("robot-02")
    ]

    # Events retain sim_tick=0, deterministic sequence_ids, and deterministic category/entity order.
    assert [e.sim_tick for e in result.emitted_events] == [0, 0, 0]
    assert [e.sequence_id for e in result.emitted_events] == [0, 1, 2]
    assert [e.category for e in result.emitted_events] == [
        EventCategory.ACTION_REJECTED,
        EventCategory.ROBOT_MOVED,
        EventCategory.TASK_UPDATED,
    ]
    assert engine.event_history == result.emitted_events


def test_inbox_deterministic_ordering_and_causality_enforcement() -> None:
    trace: list[str] = []
    world = _RecordingWorld(trace)
    r1 = _RecordingAgent(RobotId("robot-01"), trace)

    # Causality check: deliver_tick < sim_tick + 1 rejected at domain boundary.
    with pytest.raises(ValidationError, match="minimum causal delivery tick"):
        DeliveredMessage(
            recipient_id=RobotId("robot-01"),
            deliver_tick=1,
            envelope=MessageEnvelope(
                message_id=MessageId("m-retro"),
                sender_id=RobotId("robot-02"),
                sim_tick=1,
                sequence_number=0,
                expires_at_tick=4,
                message_type=MessageType.STATE,
                payload={},
            ),
        )

    # First advance engine to tick 1 so causal messages sent at tick 0 can arrive at tick 1.
    engine_boot = SimulationEngine(
        world_provider=world,
        proposal_validator=_RejectSecondValidator(trace),
        state_applicator=world,
        agents=(r1,),
    )
    engine_boot.step()
    assert engine_boot.current_tick == 1

    # Deliver unsorted messages at tick 1 and confirm deterministic inbox sort order.
    m_b_seq1 = DeliveredMessage(
        recipient_id=RobotId("robot-01"),
        deliver_tick=1,
        envelope=MessageEnvelope(
            message_id=MessageId("m2"),
            sender_id=RobotId("robot-03"),
            sim_tick=0,
            sequence_number=1,
            expires_at_tick=5,
            message_type=MessageType.STATE,
            payload={},
        ),
    )
    m_a_seq0 = DeliveredMessage(
        recipient_id=RobotId("robot-01"),
        deliver_tick=1,
        envelope=MessageEnvelope(
            message_id=MessageId("m1"),
            sender_id=RobotId("robot-02"),
            sim_tick=0,
            sequence_number=0,
            expires_at_tick=5,
            message_type=MessageType.STATE,
            payload={},
        ),
    )

    trace2: list[str] = []
    world2 = _RecordingWorld(trace2)
    agent2 = _RecordingAgent(RobotId("robot-01"), trace2)
    deliverer2 = _RecordingDeliverer(trace2, [m_b_seq1, m_a_seq0])
    engine = SimulationEngine(
        world_provider=world2,
        proposal_validator=_RejectSecondValidator(trace2),
        state_applicator=world2,
        agents=(agent2,),
        message_deliverer=deliverer2,
    )
    engine.step()  # tick 0 -> 1
    result = engine.step()  # tick 1 -> 2 receives both messages
    assert result.delivered_message_count == 2
    assert [m.envelope.sender_id for m in agent2.observed_inboxes[1]] == [
        RobotId("robot-02"),
        RobotId("robot-03"),
    ]


def test_required_collaborator_enforcement_and_failure_atomicity() -> None:
    trace: list[str] = []
    world = _RecordingWorld(trace)

    # Missing required validator prevents engine initialization.
    with pytest.raises(EngineConfigurationError, match="proposal_validator"):
        SimulationEngine(
            world_provider=world,
            proposal_validator=None,  # type: ignore[arg-type]
            state_applicator=world,
        )

    # Duplicate agent RobotId rejected.
    a1 = _RecordingAgent(RobotId("robot-01"), trace)
    a1_dup = _RecordingAgent(RobotId("robot-01"), trace)
    with pytest.raises(EngineConfigurationError, match="Duplicate agent"):
        SimulationEngine(
            world_provider=world,
            proposal_validator=_RejectSecondValidator(trace),
            state_applicator=world,
            agents=(a1, a1_dup),
        )

    # Agent exception does not advance clock or mutate world.
    failing_agent = _RecordingAgent(RobotId("robot-01"), trace, raise_err=True)
    eng_agent_fail = SimulationEngine(
        world_provider=world,
        proposal_validator=_RejectSecondValidator(trace),
        state_applicator=world,
        agents=(failing_agent,),
    )
    with pytest.raises(SimulationStepError) as exc_info:
        eng_agent_fail.step()
    assert exc_info.value.stage is SimulationStage.AGENT_DECISIONS
    assert eng_agent_fail.current_tick == 0
    assert world.tick_count == 0

    # Atomic application failure keeps prior world state unchanged and clock at 0.
    failing_world = _RecordingWorld(trace, fail_apply=True)
    ok_agent = _RecordingAgent(RobotId("robot-01"), trace)
    eng_apply_fail = SimulationEngine(
        world_provider=failing_world,
        proposal_validator=_RejectSecondValidator(trace),
        state_applicator=failing_world,
        agents=(ok_agent,),
    )
    with pytest.raises(SimulationStepError) as apply_exc:
        eng_apply_fail.step()
    assert apply_exc.value.stage is SimulationStage.ATOMIC_APPLICATION
    assert eng_apply_fail.current_tick == 0
    assert failing_world.tick_count == 0

    # Post-commit Stage 6 emission failure latches engine so committed tick is not replayed.
    dup_world = _RecordingWorld(trace)
    dup_agent = _RecordingAgent(RobotId("robot-01"), trace)
    eng_dup_evt = SimulationEngine(
        world_provider=dup_world,
        proposal_validator=_RejectSecondValidator(trace),
        state_applicator=dup_world,
        agents=(dup_agent,),
        event_injector=dup_world,
    )
    # Schedule event using same EventId that _RecordingWorld will also emit for robot-01 move.
    eng_dup_evt.schedule_event(
        ScheduledEvent(
            event_id=EventId("evt-move-0-robot-01"),
            scheduled_tick=0,
            category=EventCategory.ROBOT_MOVED,
            entity_id=RobotId("robot-01"),
        )
    )
    with pytest.raises(SimulationStepError) as emit_exc:
        eng_dup_evt.step()
    assert emit_exc.value.stage is SimulationStage.EVENT_EMISSION
    assert eng_dup_evt.current_tick == 0
    assert dup_world.tick_count == 1  # Stage 5 committed
    with pytest.raises(EngineStateError, match="already committed"):
        eng_dup_evt.step()


def test_telemetry_failure_does_not_roll_back_committed_step() -> None:
    trace: list[str] = []
    world = _RecordingWorld(trace)
    agent = _RecordingAgent(RobotId("robot-01"), trace)
    telemetry = _RecordingTelemetry(trace, fail=True)

    engine = SimulationEngine(
        world_provider=world,
        proposal_validator=_RejectSecondValidator(trace),
        state_applicator=world,
        agents=(agent,),
        telemetry_observer=telemetry,
    )
    result = engine.step()

    assert result.executed_tick == 0
    assert result.resulting_tick == 1
    assert engine.current_tick == 1
    assert world.tick_count == 1
    assert result.telemetry_ok is False
    assert len(result.telemetry_errors) == 1
    assert "MQTT broker offline" in result.telemetry_errors[0]


def test_repeatability_and_global_random_state_isolation() -> None:
    def run_two_steps() -> tuple[list[StepResult], list[str]]:
        local_trace: list[str] = []
        world = _RecordingWorld(local_trace)
        agents: tuple[AgentCycleParticipant, ...] = (
            _RecordingAgent(RobotId("robot-02"), local_trace, direction=MovementDirection.WAIT),
            _RecordingAgent(RobotId("robot-01"), local_trace, direction=MovementDirection.NORTH),
        )
        engine = SimulationEngine(
            world_provider=world,
            proposal_validator=_RejectSecondValidator(local_trace),
            state_applicator=world,
            agents=agents,
            event_injector=world,
        )
        engine.schedule_event(
            ScheduledEvent(
                event_id=EventId("evt-init"),
                scheduled_tick=0,
                category=EventCategory.SIMULATION_STARTED,
            )
        )
        return [engine.step(), engine.step()], local_trace

    random.seed(999)
    before_rng = random.getstate()
    run1, trace1 = run_two_steps()
    run2, trace2 = run_two_steps()
    assert random.getstate() == before_rng
    assert run1 == run2
    assert trace1 == trace2


def test_stage1_to_stage4_failure_boundaries_preserve_clock_and_world() -> None:
    trace: list[str] = []

    # Stage 1: scheduled event without an EventInjector fails before state changes.
    world_no_inj = _RecordingWorld(trace)
    eng_no_inj = SimulationEngine(
        world_provider=world_no_inj,
        proposal_validator=_RejectSecondValidator(trace),
        state_applicator=world_no_inj,
    )
    eng_no_inj.schedule_event(
        ScheduledEvent(
            event_id=EventId("evt-no-inj"),
            scheduled_tick=0,
            category=EventCategory.SIMULATION_STARTED,
        )
    )
    with pytest.raises(SimulationStepError) as no_inj_exc:
        eng_no_inj.step()
    assert no_inj_exc.value.stage is SimulationStage.EVENT_INJECTION
    assert eng_no_inj.current_tick == 0
    assert world_no_inj.tick_count == 0

    # Stage 1: failing EventInjector leaves clock and world unchanged.
    class _FailingInjector:
        def inject_events(
            self,
            tick: int,
            events: tuple[ScheduledEvent, ...],
        ) -> tuple[EventDraft, ...]:
            _ = (tick, events)
            raise RuntimeError("injector boom")

    eng_inj_fail = SimulationEngine(
        world_provider=world_no_inj,
        proposal_validator=_RejectSecondValidator(trace),
        state_applicator=world_no_inj,
        event_injector=_FailingInjector(),
    )
    with pytest.raises(SimulationStepError) as inj_exc:
        eng_inj_fail.step()
    assert inj_exc.value.stage is SimulationStage.EVENT_INJECTION
    assert eng_inj_fail.current_tick == 0
    assert world_no_inj.tick_count == 0

    # Stage 2: failing MessageDeliverer, wrong deliver_tick, and unregistered recipient.
    world_msg = _RecordingWorld(trace)
    eng_msg_fail = SimulationEngine(
        world_provider=world_msg,
        proposal_validator=_RejectSecondValidator(trace),
        state_applicator=world_msg,
        message_deliverer=_RecordingDeliverer(trace, fail=True),
    )
    with pytest.raises(SimulationStepError) as msg_exc:
        eng_msg_fail.step()
    assert msg_exc.value.stage is SimulationStage.MESSAGE_DELIVERY
    assert eng_msg_fail.current_tick == 0

    future_msg = DeliveredMessage(
        recipient_id=RobotId("robot-01"),
        deliver_tick=2,
        envelope=MessageEnvelope(
            message_id=MessageId("m-wrong-tick"),
            sender_id=RobotId("robot-02"),
            sim_tick=0,
            sequence_number=0,
            expires_at_tick=5,
            message_type=MessageType.STATE,
            payload={},
        ),
    )

    class _WrongTickDeliverer:
        def deliver_messages(
            self,
            tick: int,
            registered_robots: tuple[RobotId, ...],
        ) -> tuple[DeliveredMessage, ...]:
            _ = (tick, registered_robots)
            return (future_msg,)

    eng_wrong_tick = SimulationEngine(
        world_provider=world_msg,
        proposal_validator=_RejectSecondValidator(trace),
        state_applicator=world_msg,
        agents=(_RecordingAgent(RobotId("robot-01"), trace),),
        message_deliverer=_WrongTickDeliverer(),
    )
    with pytest.raises(SimulationStepError) as wt_exc:
        eng_wrong_tick.step()
    assert wt_exc.value.stage is SimulationStage.MESSAGE_DELIVERY
    assert eng_wrong_tick.current_tick == 0

    unreg_msg = DeliveredMessage(
        recipient_id=RobotId("ghost-robot"),
        deliver_tick=1,
        envelope=MessageEnvelope(
            message_id=MessageId("m-unreg"),
            sender_id=RobotId("robot-01"),
            sim_tick=0,
            sequence_number=0,
            expires_at_tick=5,
            message_type=MessageType.STATE,
            payload={},
        ),
    )
    eng_unreg = SimulationEngine(
        world_provider=world_msg,
        proposal_validator=_RejectSecondValidator(trace),
        state_applicator=world_msg,
        agents=(_RecordingAgent(RobotId("robot-01"), trace),),
        message_deliverer=_RecordingDeliverer(trace, [unreg_msg]),
    )
    eng_unreg.step()
    with pytest.raises(SimulationStepError) as unreg_exc:
        eng_unreg.step()
    assert unreg_exc.value.stage is SimulationStage.MESSAGE_DELIVERY
    assert eng_unreg.current_tick == 1

    # Stage 3: spoofed robot_id rejected before Stage 4/5.
    spoof_world = _RecordingWorld(trace)
    spoof_agent = _RecordingAgent(RobotId("robot-01"), trace, spoof_id=RobotId("robot-99"))
    eng_spoof = SimulationEngine(
        world_provider=spoof_world,
        proposal_validator=_RejectSecondValidator(trace),
        state_applicator=spoof_world,
        agents=(spoof_agent,),
    )
    with pytest.raises(SimulationStepError) as spoof_exc:
        eng_spoof.step()
    assert spoof_exc.value.stage is SimulationStage.AGENT_DECISIONS
    assert eng_spoof.current_tick == 0
    assert spoof_world.tick_count == 0

    # Stage 4: raising validator or bad partition leaves Stage 5 untouched and clock at 0.
    class _BrokenValidator:
        def __init__(self, mode: str) -> None:
            self.mode = mode

        def validate_proposals(
            self,
            tick: int,
            snapshot: WorldSnapshot,
            proposals: tuple[ProposedAction, ...],
        ) -> ProposalValidationReport:
            _ = (tick, snapshot)
            if self.mode == "raise":
                raise RuntimeError("validator crash")
            if self.mode == "overlap":
                return ProposalValidationReport(
                    accepted_actions=proposals,
                    rejected_actions=(RejectedAction(action=proposals[0], reason="dup"),),
                )
            return ProposalValidationReport(accepted_actions=(), rejected_actions=())

    for bad_mode in ("raise", "overlap", "omit"):
        val_world = _RecordingWorld(trace)
        eng_bad_val = SimulationEngine(
            world_provider=val_world,
            proposal_validator=_BrokenValidator(bad_mode),
            state_applicator=val_world,
            agents=(_RecordingAgent(RobotId("robot-01"), trace),),
        )
        with pytest.raises(SimulationStepError) as val_exc:
            eng_bad_val.step()
        assert val_exc.value.stage is SimulationStage.PROPOSAL_VALIDATION
        assert eng_bad_val.current_tick == 0
        assert val_world.tick_count == 0
        assert val_world.applied_history == []
