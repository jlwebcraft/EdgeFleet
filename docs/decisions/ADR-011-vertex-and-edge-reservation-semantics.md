# ADR-011: Vertex and Edge Reservation Semantics

- **ADR Number:** ADR-011
- **Title:** Vertex and Edge Reservation Semantics
- **Status:** Accepted
- **Date:** 2026-12-13

---

## 1. Context

[ADR-005](ADR-005-reservation-strategy.md) adopted decentralized rolling-horizon time-window reservations (`H = 5` ticks) using `(cell, tick)` claims, while [ADR-003](ADR-003-robot-footprint-and-collision.md) requires preventing both **same-cell (vertex)** collisions and **head-on edge-swap** collisions.

A targeted technical audit of `ADR-005` identified a critical representation gap: if `ReservationTable` stores only vertex entries `(cell, tick)` (with `prev_cell` left implicit), two robots proposing a head-on swap on the same tick:
- Robot A: `(0, 0) -> (1, 0)` at tick `t -> t + 1` (reserves vertex `(1, 0, t + 1)`)
- Robot B: `(1, 0) -> (0, 0)` at tick `t -> t + 1` (reserves vertex `(0, 0, t + 1)`)

hold disjoint vertex keys `(1, 0, t + 1) != (0, 0, t + 1)` and would **not** detect the edge-swap conflict from vertex keys alone. This ADR supersedes [ADR-005](ADR-005-reservation-strategy.md) to define explicit dual vertex + undirected-edge reservation semantics.

## 2. Problem Statement

What exact reservation data model, conflict-checking rules, lifecycle semantics, and verification scenarios are required so decentralized rolling-horizon reservations explicitly prevent both vertex collisions and opposite-direction edge swaps?

## 3. Decision Drivers

- **Symmetric edge-swap detection:** `A -> B` and `B -> A` during the same tick interval must collide identically regardless of which robot checks first.
- **Stationary & wait safety:** Stationary or waiting robots must remain protected from incoming robots.
- **Decentralized ownership & expiry:** Agents maintain local `ReservationTable` caches; lost release messages must never permanently lock cells.
- **Independent simulator safety:** Stage 4 of `SimulationEngine` (`ADR-001`, `ADR-003`) remains the final safety invariant enforcer even when P2P reservations fail or drop.

## 4. Alternatives Considered

### Option A: Vertex-Only `(cell, tick)` Table (Original ADR-005)
- **Summary:** Store only `(cell, tick)` keys and rely on implicit `prev_cell` inspection.
- **Pros:** Single reservation key type.
- **Cons:** Fails edge-swap detection unless callers reconstruct and cross-check every peer's prior-tick cell manually; brittle when a peer's prior cell is missing or `WAIT` steps occur.

### Option B: Dual Vertex + Directed Edge Reservation Keys
- **Summary:** Store `(cell, tick)` plus directed `(from_cell, to_cell, tick)`.
- **Pros:** Explicit transitions.
- **Cons:** Requires checking reverse key `(to_cell, from_cell, tick)` on every lookup, doubling lookup queries and risking asymmetric bugs.

### Option C: Dual Vertex + Canonical Undirected Edge Reservations
- **Summary:** Store explicit **Vertex Reservations** `(cell, tick)` and **Undirected Edge Reservations** `(min(u, v), max(u, v), tick)` where `u != v` for every movement transition `u -> v` occurring during interval `tick - 1 -> tick`.
- **Pros:** Both `A: (0,0)->(1,0)` and `B: (1,0)->(0,0)` normalize to the identical canonical edge key `(((0,0), (1,0)), t + 1)`, guaranteeing $O(1)$ symmetric detection alongside explicit `(cell, tick)` vertex checks.
- **Cons:** Stores up to `2 * H` compact entries per moving robot instead of `H` (negligible overhead for `H = 5` and `3–25+` robots).

## 5. Decision

Supersede [ADR-005](ADR-005-reservation-strategy.md) and adopt **Dual Vertex + Canonical Undirected Edge Rolling-Horizon Reservations**:

1. **Dual Reservation Primitives (`H = 5` default lookahead `[t + 1, t + H]`):**
   - **Vertex Reservation:** `VertexReservation(cell: GridCoord, tick: int, owner_id: str, sequence: int, expires_at_tick: int)` — declares intent for `owner_id` to occupy `cell` at the end of `tick`.
   - **Edge / Transition Reservation:** `EdgeReservation(edge: tuple[GridCoord, GridCoord], tick: int, owner_id: str, sequence: int, expires_at_tick: int)` where `edge = (min(from_cell, to_cell), max(from_cell, to_cell))` using lexicographical `(x, y)` order (`from_cell != to_cell`), declaring exclusive traversal of the undirected edge between `tick - 1` and `tick`.
2. **Stationary Occupancy & `WAIT` Actions:**
   - Every active, idle, charging, or failed robot occupies its current cell `c` at `t` (`VertexReservation(c, t, ...)`).
   - Executing `WAIT` at cell `c` during `t -> t + 1` emits a **Vertex Reservation** `(c, t + 1)` and **no Edge Reservation** (zero edge traversal), blocking any peer from planning or entering `c` at `t + 1`.
3. **Conflict Detection Rules:**
   - **Vertex Conflict:** Two distinct owners hold valid unexpired `VertexReservation` entries with identical `(cell, tick)`.
   - **Edge-Swap Conflict:** Two distinct owners hold valid unexpired `EdgeReservation` entries with identical `(edge, tick)` (capturing `A: u->v` and `B: v->u` symmetrically).
   - **Stationary/Occupancy Conflict:** An agent's planned `(cell, t + 1)` matches any peer's known stationary/failed occupancy at `cell` or a `WAIT` vertex reservation at `(cell, t + 1)`.
4. **Ownership, Peer Visibility & Simultaneous Requests:**
   - Each agent owns only its own entries in its local `ReservationTable` (no central reservation server) and broadcasts its active `[t + 1, t + H]` vertex + edge window via P2P (`ADR-007`).
   - Simultaneous conflicting requests are resolved deterministically (`task_priority`, accumulated `wait_age`, proximity to clear bottleneck, ascending `robot_id`); lower-priority agent yields (`WAIT` at a safe cell or replan) and respects the `1`-tick P2P propagation commitment guard (`ADR-004`).
5. **Expiry, Stale Reservations & Cancellation Release:**
   - Every entry carries `sequence` and `expires_at_tick = min(reserved_tick + 1, created_tick + reservation_ttl)`.
   - Out-of-order updates (`sequence <= last_seen_seq[owner_id]`) are discarded.
   - Upon task completion, task cancellation, or local replan, the agent increments `sequence` and publishes its updated reservation window (or empty window with cancellation marker), causing peers to replace and release all prior unconfirmed future claims for that owner immediately; lost packets expire safely at `expires_at_tick`.
6. **Deadlock Recovery & Simulator Safety Backstop:**
   - Wait-for cycles across `[t + 1, t + H]` trigger bounded priority backoff (releasing contested downstream claims and rerouting or stepping into a pull-out cell).
   - Independently of peer negotiation, Stage 4 of `SimulationEngine.step()` (`ADR-001`, `ADR-003`) enforces vertex, edge-swap, obstacle, and stationary-occupancy invariants so reservation failures never cause unflagged collisions.

## 6. Detailed Rationale

Canonical undirected edge keys `(min(A, B), max(A, B), tick)` eliminate edge-swap blind spots mathematically at the data-structure level while keeping `WAIT` steps cleanly modeled as vertex-only locks. Explicit replacement by `(owner_id, sequence)` prevents stale reservations from lingering after task cancellations or route changes, while `expires_at_tick` guarantees bounded cleanup under packet loss or robot crashes.

## 7. Positive Consequences

- Guarantees symmetric detection of `A -> B` vs. `B -> A` edge swaps (`(0,0)->(1,0)` vs. `(1,0)->(0,0)`).
- Clearly separates stationary/`WAIT` occupancy from traversal transitions.
- Preserves compact payload size and spatial-temporal aisle pipelining (`ADR-010`).

## 8. Negative Consequences

- Slightly larger reservation payload (`VertexReservation` + `EdgeReservation` entries per moving step) compared to vertex-only records.

## 9. Risks and Mitigations

| Risk | Mitigation |
|------|------------|
| `GridCoord` ordering inconsistent across modules | Define canonical total ordering on `GridCoord(x, y)` (`(x, y)` tuple order) in Phase 2 (`2.1`–`2.2`) |
| Agent enters cell before peer receives its new `EdgeReservation` | Enforce causal `>= 1`-tick commitment guard (`ADR-004`) plus Stage 4 `SimulationEngine` invariant check |

## 10. Implementation Implications

- Implement `VertexReservation`, `EdgeReservation`, canonical `normalize_edge(a, b)`, and `ReservationTable` in Phase 6 (`6.1`–`6.6`).
- All path/space-time planners (`4.6`, `6.8`) must query both vertex and edge reservation tables.

## 11. Verification Strategy

Phase 6 (`6.10`) must implement and verify these six mandatory adversarial scenarios:
1. **Same-cell convergence:** Robot A `(0,0)->(1,0)` and Robot B `(2,0)->(1,0)` at tick `t+1` detect vertex conflict at `(1,0, t+1)` and resolve with zero collision.
2. **Opposite edge traversal:** Robot A `(0,0)->(1,0)` and Robot B `(1,0)->(0,0)` at tick `t+1` collide on canonical edge `(((0,0),(1,0)), t+1)` and negotiate yield/detour with zero collision.
3. **Wait vs. approach:** Robot A executes `WAIT` at `(1,0)` at `t+1` while Robot B plans `(0,0)->(1,0)` at `t+1`; vertex lock at `(1,0, t+1)` forces B to yield or reroute.
4. **Intersection crossing:** Two orthogonal robots crossing `(2,2)` stagger reservations sequentially or yield safely.
5. **Stale reservation rejection:** Out-of-order message with lower `sequence` is discarded without overwriting newer reservation state.
6. **Reservation expiry & recovery:** Peer disconnects without sending release; reservations purge automatically at `expires_at_tick`, allowing healthy peers to resume using the cells without deadlock.

## 12. References

- [ADR-005](ADR-005-reservation-strategy.md) (Superseded)
- [ROADMAP.md](../../ROADMAP.md) — Phase 6 (`6.1`–`6.11`)
- [PRODUCT_SPEC.md](../PRODUCT_SPEC.md) — `FR-021`–`FR-025`, `FR-038`
- [ARCHITECTURE.md](../ARCHITECTURE.md) — Sections 2.E, 6.1, 6.2, 12.4

## 13. Related ADRs

- [ADR-001](ADR-001-simulation-execution-model.md) (Simulation Execution Model)
- [ADR-003](ADR-003-robot-footprint-and-collision.md) (Robot Footprint and Collision Semantics)
- [ADR-004](ADR-004-simulation-time-and-scheduling.md) (Simulation Time and Tick Scheduling)
- [ADR-005](ADR-005-reservation-strategy.md) (Superseded Reservation Strategy)
- [ADR-007](ADR-007-message-serialization.md) (Message Serialization)
