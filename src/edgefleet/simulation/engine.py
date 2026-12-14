"""Deterministic six-stage SimulationEngine and collaborator contracts (ADR-001, ADR-004)."""

from __future__ import annotations

from collections.abc import Sequence
from enum import StrEnum
from typing import Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator

from edgefleet.domain.events import SimulationEvent
from edgefleet.domain.geometry import GridCoord, MovementDirection
from edgefleet.domain.identifiers import (
    EventId,
    FrozenJsonField,
    FrozenJsonMap,
    RobotId,
    TaskId,
)
from edgefleet.domain.messaging import MessageEnvelope
from edgefleet.domain.timing import PositiveSimulationTick, SimulationTick, SimulationTimeContract
from edgefleet.simulation.clock import SimulationClock, validate_strict_tick
from edgefleet.simulation.events import (
    EventDraft,
    EventEmissionError,
    EventScheduleQueue,
    ScheduledEvent,
)


class SimulationStage(StrEnum):
    """Ordered execution stages executed during a simulation tick (ADR-001)."""

    EVENT_INJECTION = "event_injection"
    MESSAGE_DELIVERY = "message_delivery"
    AGENT_DECISIONS = "agent_decisions"
    PROPOSAL_VALIDATION = "proposal_validation"
    ATOMIC_APPLICATION = "atomic_application"
    EVENT_EMISSION = "event_emission"
    TELEMETRY_EMISSION = "telemetry_emission"


class EngineConfigurationError(ValueError):
    """Raised when required SimulationEngine collaborators or registrations are invalid."""


class EngineStateError(RuntimeError):
    """Raised if an engine step is attempted after a partial post-commit failure."""


class SimulationStepError(RuntimeError):
    """Raised when a required stage fails during tick execution."""

    def __init__(self, *, tick: int, stage: SimulationStage, message: str) -> None:
        self.tick = tick
        self.stage = stage
        super().__init__(f"[tick={tick} stage={stage.value}] {message}")


class WorldSnapshot(BaseModel):
    """Immutable pre-step world snapshot observed identically by all agents in Stage 3."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    sim_tick: SimulationTick
    state: FrozenJsonField = Field(default_factory=FrozenJsonMap)
    injected_events: tuple[ScheduledEvent, ...] = ()


class DeliveredMessage(BaseModel):
    """P2P message scheduled for causal delivery at ``deliver_tick``."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    recipient_id: RobotId
    deliver_tick: PositiveSimulationTick
    envelope: MessageEnvelope

    @model_validator(mode="after")
    def _validate_causal_delivery(self) -> DeliveredMessage:
        if self.deliver_tick < self.envelope.sim_tick + 1:
            msg = (
                f"Message '{self.envelope.message_id}' cannot be delivered at tick "
                f"{self.deliver_tick}; minimum causal delivery tick is "
                f"{self.envelope.sim_tick + 1}."
            )
            raise ValueError(msg)
        return self


class ProposedAction(BaseModel):
    """Agent-proposed movement or wait action validated simultaneously in Stage 4."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    robot_id: RobotId
    sim_tick: SimulationTick
    direction: MovementDirection
    target_cell: GridCoord | None = None
    task_id: TaskId | None = None
    ownership_epoch: StrictInt | None = Field(default=None, ge=0)
    metadata: FrozenJsonField = Field(default_factory=FrozenJsonMap)


class AgentDecisionOutput(BaseModel):
    """Immutable output returned by one independent agent decision cycle in Stage 3."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    proposed_action: ProposedAction
    outbound_messages: tuple[MessageEnvelope, ...] = ()


class RejectedAction(BaseModel):
    """Proposed action rejected by Stage 4 world-state invariant validation."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    action: ProposedAction
    reason: str = Field(min_length=1)


class ProposalValidationReport(BaseModel):
    """Stage 4 outcome partitioning submitted proposals into accepted and rejected sets."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    accepted_actions: tuple[ProposedAction, ...] = ()
    rejected_actions: tuple[RejectedAction, ...] = ()
    validation_events: tuple[EventDraft, ...] = ()


class AppliedTickOutcome(BaseModel):
    """Stage 5 atomic application summary returned by ``AtomicStateApplicator``."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    events: tuple[EventDraft, ...] = ()


class StepResult(BaseModel):
    """Immutable report describing one completed simulation tick."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    executed_tick: SimulationTick
    resulting_tick: PositiveSimulationTick
    stage_trace: tuple[SimulationStage, ...]
    injected_events: tuple[ScheduledEvent, ...]
    delivered_message_count: StrictInt = Field(ge=0)
    validation_report: ProposalValidationReport
    emitted_events: tuple[SimulationEvent, ...]
    telemetry_ok: bool = True
    telemetry_errors: tuple[str, ...] = ()


@runtime_checkable
class WorldSnapshotProvider(Protocol):
    """Provides frozen world-state payloads prior to Stage 3 agent cycles."""

    def capture_world_state(self, tick: int) -> FrozenJsonField:
        """Return world state at ``tick`` for wrapping inside ``WorldSnapshot``."""


@runtime_checkable
class EventInjector(Protocol):
    """Stage 1 adapter applying scheduled external events for ``tick``."""

    def inject_events(
        self,
        tick: int,
        events: tuple[ScheduledEvent, ...],
    ) -> tuple[EventDraft, ...]:
        """Apply external events scheduled for ``tick`` and return resulting event drafts."""


@runtime_checkable
class MessageDeliverer(Protocol):
    """Stage 2 adapter retrieving causally delivered P2P messages for ``tick``."""

    def deliver_messages(
        self,
        tick: int,
        registered_robots: tuple[RobotId, ...],
    ) -> tuple[DeliveredMessage, ...]:
        """Return messages scheduled for delivery at ``tick``."""


@runtime_checkable
class AgentCycleParticipant(Protocol):
    """Stage 3 independent robot-agent decision participant."""

    @property
    def robot_id(self) -> RobotId:
        """Return the unique ``RobotId`` owned by this agent."""

    def decide(
        self,
        snapshot: WorldSnapshot,
        inbox: tuple[DeliveredMessage, ...],
    ) -> AgentDecisionOutput:
        """Compute one proposed action and outbound P2P messages from frozen tick-``t`` inputs."""


@runtime_checkable
class ProposalValidator(Protocol):
    """Stage 4 invariant validator inspecting the full set of tick proposals."""

    def validate_proposals(
        self,
        tick: int,
        snapshot: WorldSnapshot,
        proposals: tuple[ProposedAction, ...],
    ) -> ProposalValidationReport:
        """Validate all proposed actions together without silent tie-break favoritism."""


@runtime_checkable
class AtomicStateApplicator(Protocol):
    """Stage 5 adapter committing validated tick updates atomically."""

    def apply_tick(
        self,
        tick: int,
        accepted_actions: tuple[ProposedAction, ...],
        outbound_messages: tuple[MessageEnvelope, ...],
    ) -> AppliedTickOutcome:
        """Apply validated actions and queue outbound P2P messages atomically."""


@runtime_checkable
class TelemetryObserver(Protocol):
    """Optional Stage 6 read-only telemetry sink (isolated from coordination and state)."""

    def publish_step(self, result: StepResult) -> None:
        """Observe a completed ``StepResult``; failures never roll back simulation state."""


def _require_collaborator(value: object, name: str) -> None:
    if value is None:
        msg = f"{name} is required and cannot be None."
        raise EngineConfigurationError(msg)


class SimulationEngine:
    """Deterministic six-stage simulation orchestrator (ADR-001, ADR-004).

    Owns ``SimulationClock``, external ``EventScheduleQueue``, deterministic agent
    invocation ordering, snapshot capture, and emitted ``SimulationEvent`` history.
    """

    def __init__(
        self,
        *,
        world_provider: WorldSnapshotProvider,
        proposal_validator: ProposalValidator,
        state_applicator: AtomicStateApplicator,
        agents: Sequence[AgentCycleParticipant] = (),
        event_injector: EventInjector | None = None,
        message_deliverer: MessageDeliverer | None = None,
        telemetry_observer: TelemetryObserver | None = None,
        time_contract: SimulationTimeContract | None = None,
        event_schedule: EventScheduleQueue | None = None,
    ) -> None:
        _require_collaborator(world_provider, "world_provider")
        _require_collaborator(proposal_validator, "proposal_validator")
        _require_collaborator(state_applicator, "state_applicator")

        agents_by_id: dict[RobotId, AgentCycleParticipant] = {}
        for agent in agents:
            if agent.robot_id in agents_by_id:
                msg = f"Duplicate agent RobotId '{agent.robot_id}' registered with engine."
                raise EngineConfigurationError(msg)
            agents_by_id[agent.robot_id] = agent

        self._world_provider = world_provider
        self._proposal_validator = proposal_validator
        self._state_applicator = state_applicator
        self._agents_by_id = agents_by_id
        self._sorted_robot_ids: tuple[RobotId, ...] = tuple(sorted(agents_by_id.keys()))
        self._event_injector = event_injector
        self._message_deliverer = message_deliverer
        self._telemetry_observer = telemetry_observer
        self._clock = SimulationClock(time_contract=time_contract)
        self._event_schedule = (
            event_schedule if event_schedule is not None else EventScheduleQueue()
        )
        self._event_history: list[SimulationEvent] = []
        self._emitted_event_ids: set[EventId] = set()
        self._next_sequence_id: int = 0
        self._post_commit_fault_tick: int | None = None

    @property
    def current_tick(self) -> int:
        """Return the engine clock's current logical simulation tick."""
        return self._clock.current_tick

    @property
    def time_contract(self) -> SimulationTimeContract:
        """Return the engine's immutable simulation time contract."""
        return self._clock.time_contract

    @property
    def elapsed_seconds(self) -> float | None:
        """Return elapsed simulated seconds if ``tick_duration_s`` is configured."""
        return self._clock.elapsed_seconds

    @property
    def registered_robot_ids(self) -> tuple[RobotId, ...]:
        """Return registered robot identifiers in deterministic ascending order."""
        return self._sorted_robot_ids

    @property
    def event_history(self) -> tuple[SimulationEvent, ...]:
        """Return an immutable snapshot of all emitted simulation events."""
        return tuple(self._event_history)

    def schedule_event(self, event: ScheduledEvent) -> None:
        """Schedule an external Stage 1 event against the engine's current tick."""
        self._event_schedule.schedule(event, current_tick=self._clock.current_tick)

    @staticmethod
    def _inbox_sort_key(message: DeliveredMessage) -> tuple[int, str, int, str]:
        env = message.envelope
        return (
            message.deliver_tick,
            env.sender_id.root,
            env.sequence_number,
            env.message_id.root,
        )

    @staticmethod
    def _event_draft_sort_key(draft: EventDraft) -> tuple[str, str, str]:
        entity = str(draft.entity_id) if draft.entity_id is not None else ""
        return (draft.category.value, entity, draft.event_id.root)

    def _validate_validation_report(
        self,
        *,
        tick: int,
        submitted: tuple[ProposedAction, ...],
        report: ProposalValidationReport,
    ) -> None:
        submitted_ids = [action.robot_id for action in submitted]
        accepted_ids = [action.robot_id for action in report.accepted_actions]
        rejected_ids = [item.action.robot_id for item in report.rejected_actions]

        if len(set(accepted_ids)) != len(accepted_ids) or len(set(rejected_ids)) != len(
            rejected_ids
        ):
            msg = "Validation report contains duplicate robot_id entries."
            raise SimulationStepError(
                tick=tick, stage=SimulationStage.PROPOSAL_VALIDATION, message=msg
            )

        overlap = set(accepted_ids) & set(rejected_ids)
        if overlap:
            msg = f"Validation report both accepted and rejected robot(s): {sorted(overlap)}."
            raise SimulationStepError(
                tick=tick, stage=SimulationStage.PROPOSAL_VALIDATION, message=msg
            )

        if set(accepted_ids) | set(rejected_ids) != set(submitted_ids):
            msg = "Validation report does not partition the submitted proposal robot set cleanly."
            raise SimulationStepError(
                tick=tick, stage=SimulationStage.PROPOSAL_VALIDATION, message=msg
            )

    def step(self) -> StepResult:
        """Execute one deterministic six-stage simulation tick and advance clock by +1."""
        if self._post_commit_fault_tick is not None:
            msg = (
                f"Engine halted after post-commit Stage 6 failure at tick "
                f"{self._post_commit_fault_tick}; cannot replay an already committed tick."
            )
            raise EngineStateError(msg)

        tick = self._clock.current_tick
        stage_trace: list[SimulationStage] = []
        drafts: list[EventDraft] = []

        # Stage 1: World & Fault Event Injection
        stage_trace.append(SimulationStage.EVENT_INJECTION)
        scheduled_for_tick = self._event_schedule.pending_for_tick(tick)
        if scheduled_for_tick and self._event_injector is None:
            msg = (
                f"{len(scheduled_for_tick)} scheduled event(s) exist for tick {tick}, "
                "but no EventInjector was configured."
            )
            raise SimulationStepError(tick=tick, stage=SimulationStage.EVENT_INJECTION, message=msg)
        if self._event_injector is not None:
            try:
                injected_drafts = self._event_injector.inject_events(tick, scheduled_for_tick)
            except Exception as exc:
                raise SimulationStepError(
                    tick=tick,
                    stage=SimulationStage.EVENT_INJECTION,
                    message=f"Event injection failed: {exc}",
                ) from exc
            drafts.extend(injected_drafts)
        _ = self._event_schedule.pop_for_tick(tick)

        # Capture frozen pre-step snapshot observed by all agents in Stage 3.
        try:
            raw_world_state = self._world_provider.capture_world_state(tick)
            snapshot = WorldSnapshot(
                sim_tick=tick,
                state=raw_world_state,
                injected_events=scheduled_for_tick,
            )
        except Exception as exc:
            raise SimulationStepError(
                tick=tick,
                stage=SimulationStage.EVENT_INJECTION,
                message=f"Failed to capture frozen world snapshot: {exc}",
            ) from exc

        # Stage 2: Simulated P2P Message Delivery
        stage_trace.append(SimulationStage.MESSAGE_DELIVERY)
        delivered_by_robot: dict[RobotId, list[DeliveredMessage]] = {
            rid: [] for rid in self._sorted_robot_ids
        }
        delivered_count = 0
        if self._message_deliverer is not None:
            try:
                delivered = self._message_deliverer.deliver_messages(tick, self._sorted_robot_ids)
            except Exception as exc:
                raise SimulationStepError(
                    tick=tick,
                    stage=SimulationStage.MESSAGE_DELIVERY,
                    message=f"Message delivery failed: {exc}",
                ) from exc
            for item in delivered:
                if item.deliver_tick != tick:
                    msg = (
                        f"Delivered message '{item.envelope.message_id}' has deliver_tick="
                        f"{item.deliver_tick}, expected current tick {tick}."
                    )
                    raise SimulationStepError(
                        tick=tick,
                        stage=SimulationStage.MESSAGE_DELIVERY,
                        message=msg,
                    )
                if item.recipient_id not in delivered_by_robot:
                    msg = f"Delivered message targets unregistered robot '{item.recipient_id}'."
                    raise SimulationStepError(
                        tick=tick,
                        stage=SimulationStage.MESSAGE_DELIVERY,
                        message=msg,
                    )
                delivered_by_robot[item.recipient_id].append(item)
                delivered_count += 1

        # Stage 3: Independent Agent Decision Cycles (ascending RobotId order)
        stage_trace.append(SimulationStage.AGENT_DECISIONS)
        proposals: list[ProposedAction] = []
        outbound_messages: list[MessageEnvelope] = []
        for robot_id in self._sorted_robot_ids:
            inbox = tuple(sorted(delivered_by_robot[robot_id], key=self._inbox_sort_key))
            agent = self._agents_by_id[robot_id]
            try:
                decision = agent.decide(snapshot, inbox)
            except Exception as exc:
                raise SimulationStepError(
                    tick=tick,
                    stage=SimulationStage.AGENT_DECISIONS,
                    message=f"Agent '{robot_id}' raised during decide(): {exc}",
                ) from exc
            if decision.proposed_action.robot_id != robot_id:
                msg = (
                    f"Agent '{robot_id}' proposed action for mismatched robot_id "
                    f"'{decision.proposed_action.robot_id}'."
                )
                raise SimulationStepError(
                    tick=tick,
                    stage=SimulationStage.AGENT_DECISIONS,
                    message=msg,
                )
            if decision.proposed_action.sim_tick != tick:
                msg = (
                    f"Agent '{robot_id}' proposed action for tick "
                    f"{decision.proposed_action.sim_tick}, expected {tick}."
                )
                raise SimulationStepError(
                    tick=tick,
                    stage=SimulationStage.AGENT_DECISIONS,
                    message=msg,
                )
            proposals.append(decision.proposed_action)
            outbound_messages.extend(decision.outbound_messages)

        all_proposals = tuple(proposals)

        # Stage 4: World-State Invariant Validation (full proposal set together)
        stage_trace.append(SimulationStage.PROPOSAL_VALIDATION)
        try:
            validation_report = self._proposal_validator.validate_proposals(
                tick,
                snapshot,
                all_proposals,
            )
        except SimulationStepError:
            raise
        except Exception as exc:
            raise SimulationStepError(
                tick=tick,
                stage=SimulationStage.PROPOSAL_VALIDATION,
                message=f"Proposal validation failed: {exc}",
            ) from exc

        self._validate_validation_report(
            tick=tick,
            submitted=all_proposals,
            report=validation_report,
        )
        drafts.extend(validation_report.validation_events)

        # Stage 5: Atomic State Application
        stage_trace.append(SimulationStage.ATOMIC_APPLICATION)
        try:
            applied = self._state_applicator.apply_tick(
                tick,
                validation_report.accepted_actions,
                tuple(outbound_messages),
            )
        except Exception as exc:
            raise SimulationStepError(
                tick=tick,
                stage=SimulationStage.ATOMIC_APPLICATION,
                message=f"Atomic state application failed: {exc}",
            ) from exc

        # World state is now committed for `tick`. Failures past this point must latch.
        drafts.extend(applied.events)

        # Stage 6: Deterministic Event Generation & Clock Progression
        stage_trace.append(SimulationStage.EVENT_EMISSION)
        try:
            emitted_for_tick = self._finalize_events(tick=tick, drafts=drafts)
        except Exception as exc:
            self._post_commit_fault_tick = tick
            raise SimulationStepError(
                tick=tick,
                stage=SimulationStage.EVENT_EMISSION,
                message=f"Post-commit event emission failed: {exc}",
            ) from exc

        self._event_history.extend(emitted_for_tick)
        resulting_tick = self._clock.advance()
        validate_strict_tick(resulting_tick)

        telemetry_ok = True
        telemetry_errors: list[str] = []
        if self._telemetry_observer is not None:
            stage_trace.append(SimulationStage.TELEMETRY_EMISSION)
            pre_telemetry_result = StepResult(
                executed_tick=tick,
                resulting_tick=resulting_tick,
                stage_trace=tuple(stage_trace),
                injected_events=scheduled_for_tick,
                delivered_message_count=delivered_count,
                validation_report=validation_report,
                emitted_events=emitted_for_tick,
                telemetry_ok=True,
                telemetry_errors=(),
            )
            try:
                self._telemetry_observer.publish_step(pre_telemetry_result)
            except Exception as exc:
                telemetry_ok = False
                telemetry_errors.append(f"Telemetry observer failed: {exc}")

        return StepResult(
            executed_tick=tick,
            resulting_tick=resulting_tick,
            stage_trace=tuple(stage_trace),
            injected_events=scheduled_for_tick,
            delivered_message_count=delivered_count,
            validation_report=validation_report,
            emitted_events=emitted_for_tick,
            telemetry_ok=telemetry_ok,
            telemetry_errors=tuple(telemetry_errors),
        )

    def _finalize_events(
        self,
        *,
        tick: int,
        drafts: list[EventDraft],
    ) -> tuple[SimulationEvent, ...]:
        ordered_drafts = sorted(drafts, key=self._event_draft_sort_key)
        finalized: list[SimulationEvent] = []
        seen_in_tick: set[EventId] = set()
        next_seq = self._next_sequence_id

        for draft in ordered_drafts:
            if draft.event_id in self._emitted_event_ids or draft.event_id in seen_in_tick:
                msg = f"Duplicate emitted SimulationEvent event_id '{draft.event_id}'."
                raise EventEmissionError(msg)
            seen_in_tick.add(draft.event_id)
            finalized.append(
                SimulationEvent(
                    event_id=draft.event_id,
                    sim_tick=tick,
                    sequence_id=next_seq,
                    category=draft.category,
                    entity_id=draft.entity_id,
                    data=draft.data,
                )
            )
            next_seq += 1

        self._emitted_event_ids.update(seen_in_tick)
        self._next_sequence_id = next_seq
        return tuple(finalized)
