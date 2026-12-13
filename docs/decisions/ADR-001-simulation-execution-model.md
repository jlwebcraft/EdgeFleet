# ADR-001: Simulation Execution Model

- **ADR Number:** ADR-001
- **Title:** Simulation Execution Model
- **Status:** Accepted
- **Date:** 2026-12-13

---

## 1. Context

EdgeFleet requires a custom, software-first Python warehouse simulator ([ROADMAP.md](../../ROADMAP.md) Phases 1–2, [PRODUCT_SPEC.md](../PRODUCT_SPEC.md) Section 5.1) in which multiple autonomous mobile robot (AMR) agents perceive local surroundings, exchange peer-to-peer (P2P) messages, negotiate conflicts, and advance simultaneously across a discrete 2D warehouse grid.

As established in [ARCHITECTURE.md](../ARCHITECTURE.md) Section 2.A, the Warehouse Simulation Engine holds **Simulation Execution Authority** (world clock, obstacle state, safety invariant enforcement, and accepted state transitions), while each Robot Agent holds **Robot Decision Authority** (local routing, peer negotiation, and next-action selection).

## 2. Problem Statement

Which simulation execution model should govern how time advances, how multiple agents propose movement actions, and how the simulation engine validates and commits world-state transitions?

## 3. Decision Drivers

- **Strict determinism:** Identical scenarios and random seeds must yield identical step traces and benchmark outputs.
- **Multi-agent synchronization:** Multiple independent agents must operate concurrently without race conditions or central path planning.
- **Simultaneous movement & collision safety:** Same-tick cell overlaps and head-on edge swaps must be detected and enforced cleanly.
- **Reproducibility & debuggability:** Easy step-by-step inspection, grid rendering, and regression testing.
- **Implementation simplicity:** Proportionate to a custom Python MVP simulator (`FR-001`–`FR-005`).

## 4. Alternatives Considered

### Option A: Fixed-Step Discrete-Time Simulation
- **Summary:** World time advances in uniform integer simulation ticks (`t = 0, 1, 2, ...`). Every tick executes a structured pipeline: event/fault injection → P2P message delivery → independent agent decision cycles → invariant validation → atomic world-state update → event emission.
- **Pros:** Simple multi-agent synchronization; straightforward simultaneous-movement and edge-swap validation; clean time-window reservation semantics; easy 2D grid visualization and step-by-step debugging.
- **Cons:** Less natural for modeling arbitrary continuous-time arrival latencies without tick quantization; steps all agents each tick even when idle (acceptable overhead for 3–25+ robots).

### Option B: Discrete-Event Simulation (DES)
- **Summary:** Time jumps irregularly from one scheduled event timestamp to the next using a global priority queue.
- **Pros:** Efficient when long idle gaps exist between sparse events; supports continuous-time event timestamps.
- **Cons:** Significantly harder to coordinate simultaneous peer trajectory reservations and edge-swap collision checks when agents update on asynchronous non-aligned timestamps; higher risk of subtle event-ordering bugs across P2P negotiation loops.

### Option C: Continuous-Time / Asynchronous Wall-Clock Loop
- **Summary:** Independent threads or async tasks advance using real-time timers (`asyncio.sleep`).
- **Pros:** Closer to physical hardware wall-clock timing.
- **Cons:** Violates separation of simulation time and wall-clock time; introduces OS scheduling non-determinism, destroying exact seed reproducibility.

## 5. Decision

Adopt a **Fixed-Step Discrete-Time Simulation** model for EdgeFleet.

Each discrete tick `t` executes six ordered stages:
1. **World & Fault Event Injection:** Apply scheduled task arrivals, dynamic obstacles, or fault triggers for tick `t`.
2. **Simulated P2P Message Delivery:** Deliver peer messages scheduled for tick `t` into each agent's inbox.
3. **Independent Agent Decision Cycles:** Each active Robot Agent reads its frozen local observation + inbox, runs local planning/negotiation/task logic, and emits outbound P2P messages and one **proposed action** (e.g., move or wait).
4. **World-State Invariant Validation:** The Simulation Engine validates all proposed actions simultaneously against map bounds, obstacles, cell exclusion, and edge-swap invariants.
5. **Atomic State Application:** Validated moves, battery updates, and task state transitions are committed atomically to world state; invalid/colliding proposals are rejected and logged as safety violations.
6. **Event Generation & Telemetry Emission:** Structured simulation events and optional non-blocking telemetry snapshots are emitted, then `t` increments to `t + 1`.

## 6. Detailed Rationale

Fixed-step discrete ticks directly satisfy the project's determinism (`NFR-003`), simultaneous movement validation (`FR-004`), and time-window reservation (`FR-022`) requirements while keeping implementation complexity low for Phase 2. Unlike DES, fixed ticks provide a uniform global synchronization frame for comparing Stop-and-Wait against EdgeFleet under identical step semantics. Unlike wall-clock loops, discrete ticks remain completely immune to CPU speed and OS jitter.

Crucially, the Simulation Engine never chooses routes, arbitrates peer priorities, or allocates tasks during Stage 3 or Stage 4—it strictly executes and validates agent-proposed actions.

## 7. Positive Consequences

- Bit-for-bit reproducible runs across developer machines and CI environments.
- Clean mathematical alignment with discrete time-window reservations (`ADR-005`) and tick-based scheduling (`ADR-004`).
- Simultaneous conflict detection (two robots stepping onto the same cell or swapping edges) is exact and unambiguous.

## 8. Negative Consequences

- Sub-tick kinematics and continuous velocity curves are abstracted away (documented in `PRODUCT_SPEC.md` Section 12.2).
- Idle agents still execute lightweight per-tick cycle hooks.

## 9. Risks and Mitigations

| Risk | Mitigation |
|------|------------|
| Same-tick decision leakage between agents if mutated in-place | Freeze pre-step world observations before running Stage 3 agent cycles; apply actions atomically in Stage 5 |
| Future developer puts pathfinding/arbitration inside the Simulation Engine | Enforce strict module boundaries (`ARCHITECTURE.md` Section 2.A) and unit tests proving agents operate without central planner calls |
| Quantization mismatch if real-world latencies vary | Parameterize tick duration mapping (e.g., `dt` metadata) in scenario config for reporting throughput in simulated seconds/hours |

## 10. Implementation Implications

- Implement `SimulationClock` and `SimulationEngine.step()` following the 6-stage pipeline in Phase 2.
- Agents return `ProposedAction` objects to the engine rather than mutating world occupancy directly.
- Stop-and-Wait baseline and EdgeFleet must share the exact same 6-stage engine and invariant checker.

## 11. Verification Strategy

- Unit tests verifying identical state hashes/logs across repeated runs with identical seed and scenario (`ROADMAP.md` 2.9).
- Unit tests verifying simultaneous same-cell and edge-swap action proposals are caught and rejected independently by Stage 4 validation.

## 12. References

- [ROADMAP.md](../../ROADMAP.md) — Section 0 (Non-negotiable engineering rules) & Phase 2
- [PRODUCT_SPEC.md](../PRODUCT_SPEC.md) — `FR-002`, `FR-003`, `FR-004`
- [ARCHITECTURE.md](../ARCHITECTURE.md) — Section 2.A (Simulation Execution Authority vs. Robot Decision Authority)

## 13. Related ADRs

- [ADR-002](ADR-002-grid-coordinates-and-movement.md) (Grid Coordinates and Movement)
- [ADR-003](ADR-003-robot-footprint-and-collision.md) (Robot Footprint and Collision Semantics)
- [ADR-004](ADR-004-simulation-time-and-scheduling.md) (Simulation Time and Tick Scheduling)
- [ADR-009](ADR-009-simulation-process-topology.md) (Simulation Process Topology)
