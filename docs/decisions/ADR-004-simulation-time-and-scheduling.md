# ADR-004: Simulation Time and Tick Scheduling

- **ADR Number:** ADR-004
- **Title:** Simulation Time and Tick Scheduling
- **Status:** Accepted
- **Date:** 2026-12-13

---

## 1. Context

Reproducible research and fair Stop-and-Wait vs. EdgeFleet benchmarking require identical initial scenarios and random seeds to yield identical execution traces regardless of CPU load, OS thread scheduling, or wall-clock timing ([ROADMAP.md](../../ROADMAP.md) Section 0 & `2.5`, [PRODUCT_SPEC.md](../PRODUCT_SPEC.md) `FR-002`, `FR-003`, `NFR-003`).

## 2. Problem Statement

How should logical simulation time be represented, how are agent updates, P2P message deliveries, action applications, and events ordered within each tick, and how are ties broken deterministically?

## 3. Decision Drivers

- **Wall-clock independence:** Zero reliance on `time.time()`, `datetime.now()`, or OS thread interleaving inside simulation logic.
- **Zero intra-tick leakage:** All agents decide based on tick-`t` inputs, never peeking at another agent's uncommitted tick-`t` decision.
- **Deterministic network simulation:** Latency, jitter, packet loss, duplication, and reordering must be 100% seed-reproducible.
- **Deterministic tie-breaking:** Unordered sets or hash iteration order (`PYTHONHASHSEED`) must never alter simulation outcomes.

## 4. Alternatives Considered

### Option A: Monotonic Integer Tick Clock with Sorted Snapshot-Based Scheduling
- **Summary:** Logical clock `tick: int` (`0, 1, 2, ...`), optional `tick_duration_seconds: float` metadata for reporting units. Within tick `t`, inputs are frozen, agents execute in deterministic `sorted(robot_id)` order, network messages queue for `(deliver_tick, sequence, sender_id)`, and events commit in canonical order.
- **Pros:** Completely immune to OS scheduling and Python dict/set iteration differences; deterministic P2P fault injection via seeded PRNG; trivial state snapshots and replay.
- **Cons:** Multi-round synchronous P2P negotiations that require request → reply → confirm span multiple logical ticks (e.g., 1 tick per hop) unless modeled as bounded intra-tick micro-rounds.

### Option B: Event-Loop Real-Time Coroutines (`asyncio` with Wall-Clock Sleeps)
- **Summary:** Agents run concurrently as async tasks communicating over sockets/queues in real time.
- **Pros:** Realistic async execution.
- **Cons:** Non-deterministic scheduling under varying CPU load; breaks exact seed repeatability and slows multi-seed benchmark runs.

### Option C: Random-Shuffle Agent Update Order per Tick
- **Summary:** Shuffle agent execution order every tick using PRNG.
- **Pros:** Avoids static bias toward lower IDs when agents act sequentially on shared state.
- **Cons:** Unnecessary when agents already act on a frozen pre-step snapshot and submit actions simultaneously!

## 5. Decision

Adopt a **Monotonic Integer Logical Simulation Clock and Deterministic Snapshot-Based Tick Scheduler**:

1. **Logical Simulation Clock & Tick Numbering:**
   - Time is an integer counter `tick >= 0`, starting at `tick = 0` at initialization.
   - Scenarios optionally specify `tick_duration_s` (e.g., `1.0` simulated second per tick) purely for unit conversion in reports (such as tasks/simulated-hour). Simulation logic uses integer `tick` only.
2. **Time Progression:** `tick` advances by `+1` only after Stage 5 (atomic state application) and Stage 6 (event emission) of `ADR-001` complete.
3. **Agent Update Order & Decision Cycle Timing:**
   - Before Stage 3 begins, world observations and delivered P2P inboxes for tick `t` are frozen as immutable snapshots.
   - Agents are invoked in ascending lexicographical `robot_id` order for deterministic logging/PRNG consumption, while reading **only** the frozen tick-`t` snapshot (zero intra-tick state leakage).
   - Each agent receives its own isolated seeded PRNG stream derived from `(master_seed, robot_id)` if stochastic local behaviour is ever needed, preventing one agent's PRNG calls from shifting another's stream.
4. **Message Delivery Timing:**
   - Outbound P2P messages sent during tick `t` are scheduled by the Simulated Network Layer for delivery at `deliver_tick = t + max(1, delay_ticks)` (minimum 1-tick causal propagation delay in simulation, or deterministic same-tick sub-step if explicitly configured—never negative/retroactive).
   - Simulated latency, jitter, drop, duplication, and reordering use a dedicated network PRNG seeded from `master_seed`.
   - Inbound inbox messages arriving at tick `t` are sorted deterministically by `(deliver_tick, sender_id, sequence_number, message_id)`.
5. **Action Application & Event Ordering:**
   - Proposed actions from all agents are validated simultaneously in Stage 4 (`ADR-001`) and committed atomically in Stage 5.
   - Emitted simulation events carry `(tick, event_sequence_id)` ordered deterministically by `(event_category, entity_id)` within tick `t`.
6. **Deterministic Tie-Breaking:**
   - Whenever scores, bids, priorities, or path costs tie, break ties deterministically using `(primary_metric, ..., robot_id)` (ascending lexicographical `robot_id`), never Python object IDs or unordered set iteration.

## 6. Detailed Rationale

Frozen pre-step snapshots combined with sorted `robot_id` execution, isolated per-component PRNGs, and `(deliver_tick, sender_id, sequence_number)` message ordering guarantee complete wall-clock and `PYTHONHASHSEED` independence. Requiring minimum `delay_ticks >= 1` for P2P propagation accurately reflects causal message-passing latency between independent agents without race conditions.

## 7. Positive Consequences

- Identical `(scenario, master_seed)` pairs always produce identical logs, trajectories, and metrics across OSes and runs.
- Eliminates hidden priority bias from sequential mutation order because Stage 3 observes frozen snapshots and Stage 4 validates simultaneously.
- Supports fast headless benchmarking (thousands of ticks per second without wall-clock sleeps).

## 8. Negative Consequences

- Multi-step peer handshakes (e.g., propose → ACK) take multiple ticks (`>= 2` ticks), increasing reservation lookahead requirements slightly (`ADR-005`).
- Care is required to avoid reading wall-clock `datetime.utcnow()` inside simulation logic (timestamps for observability logs must distinguish `sim_tick` from optional host `wall_time_utc`).

## 9. Risks and Mitigations

| Risk | Mitigation |
|------|------------|
| Accidental `time.time()` or `random.random()` global call breaks determinism | Prohibit global `random` module and wall-clock time in simulation/agent packages via code review and repeatability tests across delayed runs |
| Unordered `set` iteration alters tie-breaking or PRNG order | Sort keys explicitly before iterating sets/dicts in simulation and network delivery |
| `robot_id` tie-breaking always favors `robot_01` under symmetric ties | Use primary dynamic criteria first (e.g., task distance, current wait count / age, remaining slack) and `robot_id` only as final deterministic tie-breaker |

## 10. Implementation Implications

- Implement `SimulationClock`, `SeededRngRegistry`, and deterministic `MessageDeliveryQueue` in Phases 2 and 5.
- Tag every simulation event, message, and metric record with integer `sim_tick`.

## 11. Verification Strategy

- Repeatability test (`ROADMAP.md` 2.9): run identical multi-agent fault-injected scenarios twice with `PYTHONHASHSEED=1` vs `PYTHONHASHSEED=42` and assert byte-identical event traces and final metrics.

## 12. References

- [ROADMAP.md](../../ROADMAP.md) — Section 0 & Items 2.5, 5.2, 5.8
- [PRODUCT_SPEC.md](../PRODUCT_SPEC.md) — `FR-002`, `FR-003`, `FR-015`, `NFR-003`
- [ARCHITECTURE.md](../ARCHITECTURE.md) — Sections 1.5, 1.6, 6.2

## 13. Related ADRs

- [ADR-001](ADR-001-simulation-execution-model.md) (Simulation Execution Model)
- [ADR-005](ADR-005-reservation-strategy.md) (Superseded Reservation Strategy)
- [ADR-011](ADR-011-vertex-and-edge-reservation-semantics.md) (Vertex and Edge Reservation Semantics)
- [ADR-009](ADR-009-simulation-process-topology.md) (Simulation Process Topology)
- [ADR-010](ADR-010-benchmark-methodology.md) (Benchmark Methodology)
