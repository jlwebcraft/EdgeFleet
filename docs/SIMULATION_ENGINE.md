# EdgeFleet Simulation Clock and Six-Stage Engine

This document specifies the deterministic simulation clock, external event scheduling queue, and six-stage execution loop implemented in `src/edgefleet/simulation/` for **Roadmap item 2.5** (`ADR-001`, `ADR-004`).

---

## 1. Simulation Clock (`simulation/clock.py`)

- **`SimulationClock`:** Owns the monotonic integer `current_tick` starting at `0`.
- **Wall-clock independence:** Never calls `time.time()`, `datetime.now()`, or sleeps; optional `SimulationTimeContract.tick_duration_s` is strictly reporting metadata exposed via `elapsed_seconds`.
- **Strict validation:** `validate_strict_tick` rejects negative integers, booleans (`True`/`False`), floats, and strings with `ClockError`.
- **Tick progression:** Advances strictly by `+1` via `advance()` / `advance_to(target_tick)`. Backward moves, no-op advances, and jumps `> +1` raise `ClockError`.
- **Ownership boundary:** `SimulationEngine` holds a private `SimulationClock` and exposes only read-only `current_tick`, `time_contract`, and `elapsed_seconds` properties so consumers cannot advance simulation time independently of completed steps.

---

## 2. Event Scheduling & Ordering (`simulation/events.py`)

External inputs are strictly separated from emitted history:

- **`ScheduledEvent`:** Immutable external input event targeting a specific `scheduled_tick: SimulationTick`.
- **`EventScheduleQueue`:**
  - Rejects events scheduled for past ticks (`scheduled_tick < current_tick`) without silently moving them (`EventSchedulingError`).
  - Rejects duplicate `event_id` registrations (`EventSchedulingError`).
  - Pops/retrieves same-tick events deterministically ordered by `(category.value, entity_id or "", event_id, arrival_order)`.
- **`EventDraft` -> `SimulationEvent`:** Stage 6 collects `EventDraft` outputs, sorts them deterministically by `(category.value, entity_id or "", event_id)`, rejects duplicate `EventId` emissions (`EventEmissionError`), stamps `sim_tick = current_tick` and monotonic `sequence_id`, and appends immutable `SimulationEvent` entries to `engine.event_history`.

---

## 3. Six-Stage Deterministic Execution Pipeline (`simulation/engine.py`)

Each call to `SimulationEngine.step()` executes the exact ordered stages from `ADR-001`:

1. **Stage 1 — World & Fault Event Injection (`EVENT_INJECTION`):** Applies `ScheduledEvent`s for `tick` through `EventInjector`, then captures **one** immutable `WorldSnapshot(sim_tick, state: FrozenJsonMap, injected_events)` from `WorldSnapshotProvider`.
2. **Stage 2 — Simulated P2P Message Delivery (`MESSAGE_DELIVERY`):** Invokes `MessageDeliverer`, enforces causal `deliver_tick == tick` (`DeliveredMessage` enforces `deliver_tick >= envelope.sim_tick + 1`), and builds per-robot inboxes sorted deterministically by `(deliver_tick, sender_id, sequence_number, message_id)`.
3. **Stage 3 — Independent Agent Decision Cycles (`AGENT_DECISIONS`):** Invokes registered `AgentCycleParticipant`s in ascending lexicographical `RobotId` order, passing the identical frozen `WorldSnapshot` and that agent's sorted inbox. Verifies returned `ProposedAction.robot_id == agent.robot_id` and `sim_tick == tick`.
4. **Stage 4 — World-State Invariant Validation (`PROPOSAL_VALIDATION`):** Invokes required `ProposalValidator.validate_proposals(tick, snapshot, all_proposals)` once with the complete proposal tuple, verifying the returned `ProposalValidationReport` partitions all submitted `robot_id`s without silent favoritism.
5. **Stage 5 — Atomic State Application (`ATOMIC_APPLICATION`):** Invokes required `AtomicStateApplicator.apply_tick(tick, accepted_actions, outbound_messages)` to commit all accepted updates together.
6. **Stage 6 — Event Generation & Optional Telemetry (`EVENT_EMISSION`, `TELEMETRY_EMISSION`):** Finalizes deterministic `SimulationEvent` records, advances `_clock` from `t` to `t + 1`, and notifies optional `TelemetryObserver.publish_step(...)` in read-only isolation.

---

## 4. Failure Semantics & Atomicity

| Failing Stage | World State & Events | Clock After Failure | Retry / Telemetry Behaviour |
|---|---|---|---|
| Init (`proposal_validator` / `world_provider` / `state_applicator` missing, duplicate `robot_id`) | Not constructed | N/A | Raises `EngineConfigurationError` |
| Stages 1–4 (`EventInjector`, `WorldSnapshotProvider`, `MessageDeliverer`, `AgentCycleParticipant`, `ProposalValidator`) | Uncommitted; no events emitted | Stays at `t` | Raises `SimulationStepError(tick=t, stage=...)` |
| Stage 5 (`AtomicStateApplicator`) | Uncommitted (`apply_tick` must leave world unchanged) | Stays at `t` | Raises `SimulationStepError(tick=t, stage=ATOMIC_APPLICATION)` |
| Stage 6 (`EVENT_EMISSION`, e.g., duplicate `EventId`) | Stage 5 committed; tick latched as post-commit fault | Stays at `t` | Raises `SimulationStepError`; subsequent `step()` calls raise `EngineStateError` to prevent replaying committed tick `t` |
| Optional `TelemetryObserver` | Committed & events recorded | Advances to `t + 1` | Step succeeds; `StepResult.telemetry_ok == False` and `telemetry_errors` captures the failure without rollback |

---

## 5. Responsibility Boundaries & Deferred Adapters

- **Simulation Engine owns:** Logical clock, stage ordering, frozen pre-step snapshot capture, proposal-set collection, required validator/applicator boundary invocation, and deterministic event recording.
- **Agents own:** Local planning, movement intent, peer negotiation, and task bidding/ownership (deferred to Phases 3–7).
- **Deliberately deferred beyond Roadmap 2.5–2.6:**
  - Concrete runtime world-state and robot-state initialization/updates are now implemented in `edgefleet.simulation` (`RuntimeWorldSnapshot`, `RuntimeWorldState`, `initialize_robots_from_scenario`; see [ROBOT_RUNTIME_STATE.md](ROBOT_RUNTIME_STATE.md)).
  - Concrete task lifecycle state transitions (`2.7`), scenario runner and CLI (`2.8`), 2D grid visualizer (`2.10`).
  - `RobotAgent` decision logic (Phase 3), A*/Dijkstra (Phase 4), QUIC/`MessageCodec`/fault-injection delivery (Phase 5), and `CollisionChecker`/`ReservationTable` (Phase 6).

---

## 6. Executable Example (Minimal Collaborators)

```powershell
.\.venv\Scripts\python.exe -c "from edgefleet.domain import EventCategory, EventId, GridCoord, MovementDirection, RobotId; from edgefleet.simulation import AgentDecisionOutput, AppliedTickOutcome, EventDraft, ProposalValidationReport, ProposedAction, SimulationEngine;
class W:
    def capture_world_state(self, t): return {'t': t}
    def apply_tick(self, t, acc, out): return AppliedTickOutcome(events=(EventDraft(event_id=EventId(f'e-{t}'), category=EventCategory.SIMULATION_STEPPED),))
class V:
    def validate_proposals(self, t, snap, props): return ProposalValidationReport(accepted_actions=props)
class A:
    robot_id = RobotId('robot-01')
    def decide(self, snap, inbox): return AgentDecisionOutput(proposed_action=ProposedAction(robot_id=self.robot_id, sim_tick=snap.sim_tick, direction=MovementDirection.WAIT, target_cell=GridCoord(x=0, y=0)))
w = W(); eng = SimulationEngine(world_provider=w, proposal_validator=V(), state_applicator=w, agents=(A(),)); res = eng.step(); print(res.executed_tick, res.resulting_tick, len(res.emitted_events))"
```
