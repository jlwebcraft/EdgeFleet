# ADR-005: Reservation Strategy

- **ADR Number:** ADR-005
- **Title:** Reservation Strategy
- **Status:** Superseded by [ADR-011](ADR-011-vertex-and-edge-reservation-semantics.md)
- **Date:** 2026-12-13

> **Superseded Notice (2026-12-13):** This ADR is superseded by [ADR-011: Vertex and Edge Reservation Semantics](ADR-011-vertex-and-edge-reservation-semantics.md), which replaces implicit `prev_cell` edge-swap handling with explicit dual vertex `(cell, tick)` and canonical undirected edge `(min(A, B), max(A, B), tick)` reservations, wait/stationary semantics, cancellation release, and verification scenarios.

---

## 1. Context

To achieve zero inter-robot collisions while outperforming conservative Stop-and-Wait coordination, EdgeFleet agents must coordinate upcoming movements through shared aisles and intersections before physically colliding ([PRODUCT_SPEC.md](../PRODUCT_SPEC.md) `FR-021`–`FR-025`, [ARCHITECTURE.md](../ARCHITECTURE.md) Section 2.E). Because P2P communication has causal tick delay and possible packet loss, reservations must handle staleness and expiry safely without relying on a centralized reservation server.

## 2. Problem Statement

What reservation scope, time-window granularity, ownership, expiry, release, and deadlock-interaction model should EdgeFleet use for decentralized movement coordination?

## 3. Decision Drivers

- **Decentralization:** Reservations live in agent-local tables and peer P2P exchanges—never in a central reservation server.
- **High aisle concurrency:** Multiple robots should safely follow one another or cross intersections separated in time without locking entire warehouse paths.
- **Bounded communication & memory:** Reservation payloads must stay compact as fleet size grows to 10–25+ robots.
- **Fault & stale-state safety:** Lost release messages or crashed robots must never permanently lock warehouse cells.

## 4. Alternatives Considered

### Option A: Current-Cell Only Reservations
- **Summary:** Robots only announce the single cell they currently occupy.
- **Pros:** Minimal message size.
- **Cons:** No predictive conflict lookahead; degrades into reactive Stop-and-Wait and struggles with head-on narrow aisle deadlocks.

### Option B: Next-Step Only Reservations (1-Tick Ahead)
- **Summary:** Robots reserve only `t + 1`.
- **Pros:** Tiny payload.
- **Cons:** Insufficient lookahead when P2P negotiation/ack takes `>= 2` ticks or when entering narrow multi-cell aisles where early yielding prevents head-on lockups.

### Option C: Full-Route Reservations
- **Summary:** Robots reserve every cell along their entire path from current position to destination.
- **Pros:** Guarantees clear path once acquired.
- **Cons:** Severely starves other robots by locking distant intersections minutes in advance, scales poorly, and becomes stale immediately when any robot replans.

### Option D: Rolling-Horizon Discrete Time-Window Reservations
- **Summary:** Each robot reserves a bounded sliding lookahead window `[t + 1, t + H]` (e.g., default horizon `H = 5` ticks, configurable per scenario) of discrete `(x, y, tick)` cell claims with explicit `expires_at_tick` TTL.
- **Pros:** Supports predictive conflict and swap detection across narrow intersections, allows pipelined following in the same aisle (Robot B occupies cell `c` at `t + 3` after Robot A vacates `c` at `t + 2`), bounds payload size to `<= H + 1` steps, and expires automatically if a peer fails or disconnects.
- **Cons:** Requires deterministic priority tie-breaking when two peers simultaneously claim the same `(x, y, tick)` window and bounded deadlock recovery for cyclic holds.

## 5. Decision

Adopt **Decentralized Rolling-Horizon Time-Window Reservations** with exact per-tick cell granularity:

1. **Reservation Granularity & Intervals:**
   - Each reservation entry is a discrete tick-cell claim `(cell: GridCoord, tick: int)` (implicitly covering transition `(prev_cell -> cell)` at `tick - 1 -> tick` for edge-swap detection).
   - Default rolling lookahead horizon `H = 5` ticks ahead (`[t + 1, t + H]`, configurable via scenario settings to tune for narrow-aisle depth or `>= 2`-tick P2P negotiation latency).
2. **Reservation Ownership & Peer Visibility:**
   - Each agent owns and maintains its own local `ReservationTable` (holding its own active reservations plus a peer cache of valid peer reservations received via P2P).
   - There is **no central reservation server**; agents broadcast active reservation windows in their periodic/event-driven P2P state/intent updates.
3. **Reservation Expiry (TTL):**
   - Every reservation carries `created_tick`, `sequence_number`, and `expires_at_tick = min(reserved_tick + 1, created_tick + reservation_ttl)` (default `reservation_ttl` bounded relative to `H`, e.g., `H + 3` ticks).
   - Once `current_tick >= expires_at_tick`, peers automatically purge the entry.
4. **Conflict Detection:**
   - Two reservations conflict if: (a) both claim the same `(x, y, tick)` (vertex conflict), or (b) Agent `A` claims `(u at t-1, v at t)` while Agent `B` claims `(v at t-1, u at t)` (head-on edge swap).
5. **Negotiation & Release Conditions:**
   - Agents compare conflicting windows using deterministic priority rules (e.g., higher task priority, longer accumulated wait age / anti-starvation boost, closer to clearing bottleneck, final tie-break `robot_id`).
   - Lower-priority agent yields (inserts `WAIT` at a safe non-blocking cell or triggers local A* reroute avoiding the contested `(x, y, tick)` window) and broadcasts an updated reservation window, implicitly releasing cancelled future claims via higher `sequence_number`.
   - Reservations are explicitly released upon task completion, local replan, or agent failure broadcast.
6. **Stale Reservation Handling & Partition Safety:**
   - Out-of-order reservation messages with `sequence_number <= last_seen_seq` are discarded.
   - If a peer stops sending heartbeats/renewals, its reservations expire naturally at `expires_at_tick`; agents must not enter an unconfirmed cell if a valid unexpired peer reservation exists or if partition ambiguity prevents verifying nearby peer safety.
7. **Deadlock Interaction:**
   - Waiting/yielding respects existing reservations; if a wait-for cycle forms (detected via local peer dependency graph over `H`), bounded deadlock recovery triggers priority backoff (temporarily releasing downstream contested claims and replanning an alternate path or stepping into a pull-out cell).

## 6. Detailed Rationale

Rolling-horizon discrete `(x, y, tick)` reservations give EdgeFleet predictive multi-step conflict avoidance without the starvation of full-route locks or the blindness of 1-step reservations. Because time-indexed claims only reserve a cell at the exact ticks the robot traverses it, trailing robots can pipeline immediately behind leading robots, directly driving throughput gains over Stop-and-Wait. Explicit TTL expiry guarantees resilience against lost release messages and crashed peers.

## 7. Positive Consequences

- Enables spatial-temporal pipelining in shared corridors (critical for achieving `>= 20%` completion-time reduction over Stop-and-Wait).
- Exact alignment with `ADR-001` ticks, `ADR-002` `GridCoord`, and `ADR-003` vertex/edge-swap invariants.
- Bounded message overhead independent of total warehouse map size.

## 8. Negative Consequences

- Horizon `H` too short on long single-lane corridors without passing bays can allow two robots to enter opposite ends before seeing each other (mitigated by deadlock recovery and map-appropriate `H` configuration).
- Requires agents to respect `1`-tick P2P propagation delay (`ADR-004`): an agent should not move into a newly claimed contested cell before its reservation/intent has been observable for at least the negotiation guard window unless already holding a valid safe local cell.

## 9. Risks and Mitigations

| Risk | Mitigation |
|------|------------|
| Simultaneous conflicting claims cause both robots to enter cell `c` on the very next tick | Require a conservative commitment guard (e.g., only enter a contested cell if no peer conflict was observed within negotiation window and higher deterministic priority holds) + Stage 4 Simulation invariant check |
| Stalled robot's reservation expires while it still physically occupies cell `c` | Stationary robot occupancy (`ADR-003`) remains visible via local perception / last-known failed-robot position; peers treat failed/stalled robot cell as blocked |
| Livelock during symmetric rerouting | Deterministic priority aging (wait-time boost) + bounded retry backoff (`FR-025`) |

## 10. Implementation Implications

- Implement `TimeWindowReservation(owner_id, cell, tick, prev_cell, sequence, expires_at_tick)` and local `ReservationTable` in Phase 6 (`6.3`).
- A* / time-expanded replanning (`4.6` / `6.8`) can treat conflicting peer `(cell, tick)` claims as temporary space-time obstacles.

## 11. Verification Strategy

- Adversarial test scenarios (`ROADMAP.md` 6.10): head-on 2-robot encounter, 4-way intersection crossing, same-direction pipelined following, stale reservation expiry after dropped message, simultaneous claim tie-breaking, and multi-robot deadlock recovery.

## 12. References

- [ROADMAP.md](../../ROADMAP.md) — Phase 6 (`6.1`–`6.11`)
- [PRODUCT_SPEC.md](../PRODUCT_SPEC.md) — `FR-021`–`FR-025`, `FR-038`
- [ARCHITECTURE.md](../ARCHITECTURE.md) — Sections 2.E, 6.1, 6.2, 12.4

## 13. Related ADRs

- [ADR-001](ADR-001-simulation-execution-model.md) (Simulation Execution Model)
- [ADR-003](ADR-003-robot-footprint-and-collision.md) (Robot Footprint and Collision Semantics)
- [ADR-004](ADR-004-simulation-time-and-scheduling.md) (Simulation Time and Tick Scheduling)
- [ADR-007](ADR-007-message-serialization.md) (Message Serialization)
