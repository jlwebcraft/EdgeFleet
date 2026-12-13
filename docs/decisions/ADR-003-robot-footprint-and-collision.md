# ADR-003: Robot Footprint and Collision Semantics

- **ADR Number:** ADR-003
- **Title:** Robot Footprint and Collision Semantics
- **Status:** Accepted
- **Date:** 2026-12-13

---

## 1. Context

EdgeFleet's primary SIH safety target is **zero inter-robot collisions** across the defined simulation evaluation suite ([PRODUCT_SPEC.md](../PRODUCT_SPEC.md) Section 2.1). Both the Warehouse Simulation Engine (safety invariant enforcement) and individual Robot Agents (predictive conflict detection and negotiation) require an unambiguous definition of robot spatial footprint and what transitions constitute a collision.

## 2. Problem Statement

How should a robot's physical footprint be represented on the warehouse grid in the MVP, and what exact movement/occupancy conditions define a collision?

## 3. Decision Drivers

- **Unambiguous safety invariants:** Zero gray areas between "safe pass" and "collision".
- **Consistency with 4-connected grid (`ADR-002`):** Seamless integration with discrete cell reservations and pathfinding.
- **Extensibility:** Future ability to represent physical AMR dimensions or safety buffers.
- **Strict responsibility split:** Simulation enforces invariants; Robot Agents prevent conflicts via P2P negotiation.

## 4. Alternatives Considered

### Option A: Single-Cell Occupancy (`1x1` Cell Footprint)
- **Summary:** Each robot occupies exactly one grid cell `(x, y)` per tick; cell size corresponds to one robot width plus operational clearance.
- **Pros:** Exact correspondence with grid pathfinding and time-window cell reservations; fast $O(1)$ occupancy lookup; unambiguous edge-swap definition.
- **Cons:** Assumes uniform robot dimensions fitting one grid cell; tight turns or heterogeneous robot sizes require finer grid resolution or future multi-cell models.

### Option B: Multi-Cell Rectangular Footprint (e.g., `2x2` or `L x W` cells)
- **Summary:** Robots span multiple grid cells based on orientation.
- **Pros:** Supports heterogeneous robot sizes on a fixed grid.
- **Cons:** Complicates rotation modeling, aisle sizing, reservation tables, and pathfinding state space (`(x, y, heading)`) prematurely for the MVP.

### Option C: Continuous Geometric / Polygon Footprint
- **Summary:** Polygons or circles evaluated with continuous swept-volume geometry.
- **Pros:** High fidelity for physical kinematic simulation.
- **Cons:** Incompatible with a discrete custom Python grid simulator (`ROADMAP.md` Section 0) and disproportionate complexity for the MVP.

## 5. Decision

Adopt **Single-Cell Occupancy (`1x1` cell)** for the EdgeFleet MVP, governed by the following formal **Collision Semantics** enforced by the Simulation Engine:

1. **Same-Cell Collision (Vertex Conflict):** Two or more active robots attempt to occupy the same cell `(x, y)` at tick `t + 1`.
2. **Head-On Edge Swap (Edge Conflict):** Robot `A` at cell `u` moves to `v` while Robot `B` at cell `v` simultaneously moves to `u` during the same tick transition `t -> t + 1`.
3. **Static or Dynamic Obstacle Collision:** A robot attempts to step onto a cell containing a static obstacle, map boundary, or active dynamic obstacle.
4. **Stationary / Failed Robot Occupancy:** A stationary, waiting, charging, or failed/offline robot continues to occupy its current cell `(x, y)`; another robot attempting to step into `(x, y)` triggers a collision invariant violation unless that cell has been explicitly cleared (e.g., robot removed from grid).
5. **Simultaneous Convergent Movement:** If multiple robots propose moving into the same vacant cell `c` on the same tick, the Simulation Engine flags a safety violation (preventing unsafe multi-occupancy rather than silently picking a winner!).

## 6. Detailed Rationale

Single-cell occupancy (where each grid cell models one AMR envelope plus safety margin) is the cleanest representation compatible with `ADR-001` (fixed-step ticks) and `ADR-002` (4-connected grid). Importantly, under simultaneous movement, **no silent winner selection** occurs when two robots target the same cell: if decentralized peer negotiation fails and two robots attempt an illegal transition, the Simulation Engine explicitly detects and records the collision invariant violation (`FR-004`).

To preserve extensibility toward physical AMR footprints, footprint occupancy queries are routed through a `FootprintModel.occupied_cells(pose)` abstraction so future work can return multi-cell or buffered footprints without changing the simulator's invariant interface.

## 7. Positive Consequences

- Zero ambiguity in collision counting (`FR-004`, `ADR-010`).
- Directly supports vertex (`(x, y, t)`) and edge-swap (`u <-> v` at `t`) conflict prediction in `ADR-005`.
- Keeps path planning in 2D `(x, y)` space with time-window checks rather than requiring high-dimensional polygon collision checks.

## 8. Negative Consequences

- Assumes all MVP robots have uniform `1x1` cell size; heterogeneous robot widths require subdividing the grid or upgrading `FootprintModel` later.

## 9. Risks and Mitigations

| Risk | Mitigation |
|------|------------|
| Simulator hides a conflict by silently letting one robot move and dropping the other | Explicitly treat conflicting same-tick proposals as safety invariant violations and log/fail the safety test suite |
| Stalled/failed robot blocks a critical 1-cell aisle permanently | Documented in `PRODUCT_SPEC.md` Workflow 6; peers treat failed robot's cell as an obstacle and reroute around alternate aisles |
| Coupling code directly to single-cell assumption | Encapsulate footprint checks inside `FootprintModel` in Phase 2 / 6 (`ROADMAP.md` 2.2, 6.1) |

## 10. Implementation Implications

- Implement `FootprintModel` (default `SingleCellFootprint`) in Phase 2 (`2.2`) and `CollisionChecker` checking vertex, edge-swap, obstacle, and stationary-occupancy invariants in Stage 4 of `SimulationEngine.step()`.
- Conflict detection in Phase 6 (`6.1`, `6.2`) must check both same-cell and edge-swap overlaps across reservations.

## 11. Verification Strategy

- Adversarial unit tests (`ROADMAP.md` 6.10): head-on 2-robot swap, 2-robot convergence onto 1 cell, moving into a stationary/failed robot, moving into a dynamic obstacle.
- Automated invariant check confirming `collision_count == 0` across all EdgeFleet safety evaluation suites.

## 12. References

- [ROADMAP.md](../../ROADMAP.md) — Items 2.2, 6.1, 6.10, 6.11
- [PRODUCT_SPEC.md](../PRODUCT_SPEC.md) — `FR-004`, `FR-021`, `NFR-001`
- [ARCHITECTURE.md](../ARCHITECTURE.md) — Section 2.A & Section 5.6

## 13. Related ADRs

- [ADR-001](ADR-001-simulation-execution-model.md) (Simulation Execution Model)
- [ADR-002](ADR-002-grid-coordinates-and-movement.md) (Grid Coordinates and Movement)
- [ADR-005](ADR-005-reservation-strategy.md) (Superseded Reservation Strategy)
- [ADR-011](ADR-011-vertex-and-edge-reservation-semantics.md) (Vertex and Edge Reservation Semantics)
