# ADR-002: Grid Coordinates and Movement

- **ADR Number:** ADR-002
- **Title:** Grid Coordinates and Movement
- **Status:** Accepted
- **Date:** 2026-12-13

---

## 1. Context

EdgeFleet models warehouses as discrete 2D occupancy grids shared conceptually across the Simulation Engine, Robot Agents, A*/Dijkstra Path Planners, Reservation Tables, and the Next.js 2D visualization dashboard. Ambiguity between `(x, y)` Cartesian coordinates and `(row, col)` matrix indexing is a frequent source of off-by-one and axis-inversion bugs.

## 2. Problem Statement

What coordinate origin, axis orientation, array indexing convention, boundary rule, and grid movement connectivity model should EdgeFleet standardize for the MVP?

## 3. Decision Drivers

- **Zero axis ambiguity:** Unambiguous mapping between simulation coordinates, pathfinding nodes, and 2D screen rendering.
- **A* heuristic admissibility:** Exact, fast admissible heuristic matching the movement model.
- **Collision simplicity:** Clear same-cell and edge-swap collision rules without diagonal corner-cutting edge cases.
- **Extensibility:** Domain model should allow future movement extensions without rewriting core map formats.

## 4. Alternatives Considered

### Option A: Top-Left Origin `(0, 0)`, `(x, y)` Coordinates, 4-Connected Movement
- **Summary:** `x` increases left-to-right (`0 .. width - 1`), `y` increases top-to-bottom (`0 .. height - 1`), grid storage indexed `[y][x]`, movement restricted to North/East/South/West + Wait.
- **Pros:** Matches standard 2D image/screen/canvas coordinates used in Next.js UI and ASCII terminal grids; eliminates diagonal corner-cutting through static obstacle corners; Manhattan distance is exact and trivially admissible for A*; edge-swap collisions occur only on cardinal edges.
- **Cons:** Paths around corners are staircase-shaped (`L1` metric) rather than Euclidean diagonal shortcuts.

### Option B: Bottom-Left Origin `(0, 0)`, 8-Connected Movement
- **Summary:** Standard Cartesian Y-up coordinates with diagonal moves (`sqrt(2)` cost).
- **Pros:** Shorter Euclidean-like paths in open floor areas.
- **Cons:** Requires explicit diagonal corner-cutting prohibition rules around obstacle corners, octile-distance floating-point heuristics (risking float tie-break drift), crossing-diagonal collision checks (two diagonals intersecting in mid-air without sharing endpoints!), and Y-axis inversion on every UI/debug grid render.

## 5. Decision

Standardize on the following grid and movement conventions for the EdgeFleet MVP:

1. **Grid Origin & Axes:** Top-left origin `(0, 0)` where `x` is the horizontal column index (`0 <= x < width`, increasing East/right) and `y` is the vertical row index (`0 <= y < height`, increasing South/down).
2. **Coordinate & Indexing Representation:** Public domain positions use typed `GridCoord(x: int, y: int)` values; 2D matrix storage internally indexes as `grid[y][x]`.
3. **Grid Boundaries:** Valid traversable cells strictly satisfy `0 <= x < width` and `0 <= y < height`; out-of-bounds steps are rejected by the Simulation Engine.
4. **Movement Connectivity:** **4-connected cardinal movement** plus stationary wait:
   - `NORTH = (0, -1)`
   - `EAST = (+1, 0)`
   - `SOUTH = (0, +1)`
   - `WEST = (-1, 0)`
   - `WAIT = (0, 0)`
   Each cardinal step has uniform movement cost `1`; `WAIT` has step cost `1` in time (for time-expanded/wait planning) or configured wait penalty in path cost.
5. **A* Admissible Heuristic:** **Manhattan distance** `h(a, b) = abs(a.x - b.x) + abs(a.y - b.y)`.

## 6. Detailed Rationale

Top-left `(x, y)` with `grid[y][x]` aligns directly with 2D array layouts, JSON map representations, debug grid printers, and HTML5/SVG dashboard canvases, eliminating coordinate-flipping bugs. Restricting MVP navigation to 4-connected cardinal moves accurately reflects orthogonal warehouse shelving/aisle layouts while completely avoiding diagonal corner-cutting bugs and floating-point cost rounding. Manhattan distance is integer-exact, admissible, and consistent for 4-connected unit-cost grids, guaranteeing A* finds optimal shortest paths identical in cost to Dijkstra.

To support future extensions, neighbor generation is isolated behind a `GridGraph` / `MovementModel` interface so 8-connected or turn-cost models can be introduced later without altering `GridCoord` or map bounds.

## 7. Positive Consequences

- Exact integer arithmetic in A* and Dijkstra avoids floating-point comparison issues in deterministic tie-breaking.
- Eliminates diagonal crossing collisions and obstacle corner-clipping edge cases.
- Direct 1:1 visual correspondence between simulator logs, debug renders, and dashboard maps.

## 8. Negative Consequences

- Robots cannot cut diagonally across open bays (distance slightly higher than Euclidean in wide open zones, though both baseline and EdgeFleet share the same constraint fairly).
- Developers accustomed to `grid[x][y]` must consistently use `GridCoord(x, y)` and internal `grid[y][x]`.

## 9. Risks and Mitigations

| Risk | Mitigation |
|------|------------|
| Developer confuses `(x, y)` with `(row, col)` | Expose `GridCoord(x, y)` dataclass everywhere in public APIs; encapsulate raw `grid[y][x]` storage inside `WarehouseMap` methods |
| Turn penalties needed later for realistic AMR rotation times | Keep `MovementModel.step_cost(state, next_state)` extensible in `GridGraph` (`ROADMAP.md` 4.1) |

## 10. Implementation Implications

- Domain models (`2.1`, `2.2`) must define `GridCoord(x, y)` and validate `0 <= x < width`, `0 <= y < height`.
- `GridGraph` (`4.1`) generates 4-connected neighbors in deterministic order (e.g., `NORTH, EAST, SOUTH, WEST`).
- A* (`4.3`) uses Manhattan distance heuristic.

## 11. Verification Strategy

- Unit tests verifying bounds checking, `(x, y)` ↔ `grid[y][x]` consistency, and obstacle exclusion.
- Pathfinding property tests verifying A* path cost equals Dijkstra optimal cost on randomized obstacle maps (`ROADMAP.md` 4.7).

## 12. References

- [ROADMAP.md](../../ROADMAP.md) — Items 2.2, 4.1–4.3
- [PRODUCT_SPEC.md](../PRODUCT_SPEC.md) — `FR-001`, `FR-011`, `FR-012`
- [ARCHITECTURE.md](../ARCHITECTURE.md) — Section 2.C & Section 11

## 13. Related ADRs

- [ADR-001](ADR-001-simulation-execution-model.md) (Simulation Execution Model)
- [ADR-003](ADR-003-robot-footprint-and-collision.md) (Robot Footprint and Collision Semantics)
- [ADR-010](ADR-010-benchmark-methodology.md) (Benchmark Methodology)
