# EdgeFleet Local Perception and Occupancy Views (`LocalPerception`)

This document describes the Phase 3 **Roadmap item `3.2`** agent-local perception subsystem implemented in [`src/edgefleet/agents/perception.py`](../src/edgefleet/agents/perception.py) and serialized through [`RuntimeWorldSnapshot.to_json_state()`](../src/edgefleet/simulation/world.py).

---

## 1. Purpose of Agent-Local Perception

During Stage 3 (`SimulationStage.AGENT_DECISIONS`), every [`RobotAgent`](../src/edgefleet/agents/robot.py) builds an independent, immutable local view of its warehouse surroundings directly from the frozen pre-step [`WorldSnapshot`](../src/edgefleet/simulation/engine.py) without touching authoritative world objects or sibling agents (`ADR-001`, `ADR-004`, `ADR-009`).

---

## 2. `LocalPerception` Model and Fields

`LocalPerception` is a frozen Pydantic `BaseModel` (`extra="forbid"`) exposing:

- `observer_id`: `RobotId` of the observing robot.
- `observer_position`: `GridCoord` of the observing robot.
- `sim_tick`: logical `SimulationTick` matching `WorldSnapshot.sim_tick`.
- `map_id`, `map_width`, `map_height`: warehouse map identity and dimensions.
- `perception_radius`: configured non-negative Manhattan perception radius.
- `perceived_cells`: canonically row-major `(y, x)` tuple of `PerceivedCell` entries inside range.
- `nearby_obstacles`: canonically sorted tuple of `StaticObstacle` entries inside range.
- `nearby_robots`: canonically sorted tuple of `PerceivedRobot` observations inside range (excluding `observer_id`).

Read-only query helpers on `LocalPerception`:
- `is_observed(coord)` / `cell_at(coord)`: checks whether `coord` lies inside the agent's local window.
- `is_known_traversable(coord)`: returns `True` **only** when `coord` is observed **and** statically traversable (`False` for unobserved cells as well as static obstacles).
- `occupancy_at(coord)`, `occupied_cells()`, and `free_cells()`.

---

## 3. Perception Configuration and Manhattan Radius

`PerceptionConfig` configures:

- `radius: StrictInt >= 0` (default `DEFAULT_PERCEPTION_RADIUS = 2`).

A cell or entity at `(x2, y2)` is included when:

`abs(x1 - x2) + abs(y1 - y2) <= radius`

Map boundaries clip perceived coordinates naturally at `[0, map_width) x [0, map_height)`. `radius` is strictly a configurable grid-simulator parameter, not a physical LiDAR, camera, ray-casting, sensor-noise, or occlusion model.

---

## 4. Static Warehouse Map Representation & World Snapshot Serialization

`RuntimeWorldSnapshot.to_json_state()` serializes deterministic immutable JSON-compatible warehouse layout data under `"warehouse_map"` (while preserving all existing top-level keys `scenario_id`, `map_id`, `width`, `height`, `sim_tick`, `task_ids`, `task_states`, and `robots`):

- `cells`: complete row-major `(y, x)` grid of `{x, y, kind}`.
- `static_obstacles`: canonically ordered `StaticObstacle` records (`obstacle_id`, `position`, `kind`, `label`).
- `pickup_stations` and `drop_off_stations`: canonically ordered `Station` records (`station_id`, `position`, `station_type`, `label`).

Each `PerceivedCell` preserves `coord`, `kind`, `is_traversable`, optional `station`, and optional `static_obstacle`. Unobserved cells are absent from `perceived_cells`, ensuring callers never confuse unknown space with known free cells.

---

## 5. Nearby Robot Observations (`PerceivedRobot`)

Each entry in `LocalPerception.nearby_robots` carries minimal read-only state:

- `robot_id` (`RobotId`), `position` (`GridCoord`)
- `availability` (`RobotAvailability`), `health` (`RobotHealthStatus`)
- `battery_level`, `battery_capacity`
- `state_version`, `updated_at_tick`

Key rules:
- The observing robot never appears in its own `nearby_robots`.
- Robots are sorted deterministically by ascending `RobotId`.
- `FAILED`, `OFFLINE`, `BLOCKED`, and `CHARGING` robots remain visible whenever spatially within `radius` because their physical cell occupancy still matters.

---

## 6. Occupancy Classification (`CellOccupancyStatus`)

Each `PerceivedCell` carries one explicit occupancy state:

- `CellOccupancyStatus.FREE`: statically traversable cell with no robot or obstacle (`occupant_robot_id=None`).
- `CellOccupancyStatus.STATIC_OBSTACLE`: `CellKind.OBSTACLE` cell carrying its matching `StaticObstacle`.
- `CellOccupancyStatus.OCCUPIED_BY_ROBOT`: traversable cell occupied by another nearby robot (`occupant_robot_id` set).
- `CellOccupancyStatus.SELF`: traversable cell occupied by `observer_id` (`occupant_robot_id == observer_id`).

Contradictory occupancy (two robots on the same cell, a robot or observer placed on a static obstacle, missing or duplicate observer records in `WorldSnapshot['robots']`, or observer position contradicting serialized robot position) raises `PerceptionError` immediately without silently picking a winner. Occupancy consistency—including unique `SELF` placement at `observer_position`, 1:1 correspondence between `OCCUPIED_BY_ROBOT` cells and `nearby_robots`, and 1:1 identity/position correspondence between obstacle cells and `nearby_obstacles`—is enforced at both `build_local_perception()` construction and `LocalPerception` model validation.

---

## 7. Snapshot-to-Perception Construction (`build_local_perception`)

`build_local_perception(*, observer_id, observer_position, snapshot, config=None)`:

1. Validates input types, `PerceptionConfig`, and strict integer `sim_tick`.
2. Checks `WorldSnapshot.state['sim_tick']` consistency when present.
3. Reconstructs and validates `"warehouse_map"` bounds, full grid coverage, obstacle 1:1 consistency, and station placement without exposing mutable or authoritative map objects.
4. Validates `"robots"` existence, uniqueness of `RobotId`, bounds, non-obstacle placement, and absence of multi-robot coordinate collisions.
5. Requires `observer_id` to exist exactly once in `"robots"` and verifies its authoritative serialized position matches `observer_position` (raising `PerceptionError` if absent or mismatched).
6. Clips cells, static obstacles, stations, and peer robots deterministically by Manhattan distance and canonical ordering without mutating `snapshot`.

---

## 8. Integration with `RobotAgent` and `AgentDecisionPolicy`

- `RobotAgent.__init__` and `RobotAgent.from_definition` accept `perception_config: PerceptionConfig | None = None`.
- `RobotAgent.perceive(snapshot)` computes a fresh immutable `LocalPerception` without mutating `local_state`, wrapping `PerceptionError` into `AgentDecisionError`.
- `RobotAgent.observe_perception(perception)` atomically ingests `nearby_robots` into the agent's versioned [`PeerStateCache` / `LocalStateSnapshot`](LOCAL_STATE_SNAPSHOTS.md) without silently dropping previously observed out-of-range peers.
- `RobotAgent.decide(snapshot, inbox)` runs `perceive(snapshot)` -> `observe_perception(perception)` and passes `(local_state=..., perception=..., local_intent=..., local_state_snapshot=..., sim_tick=..., inbox=...)` to `AgentDecisionPolicy.select_decision(...)`. Policies still never receive `WorldSnapshot`, `RuntimeWorldState`, `SimulationEngine`, or sibling `RobotAgent` instances.
- `DefaultWaitPolicy` continues proposing a stationary `MovementDirection.WAIT` at `local_state.position`.
- `LocalIntentProposalPolicy` converts an agent's own active `LocalIntent` (when `RobotAvailability.NAVIGATING` and `next_action` is present) into a deterministic `ProposedAction` without path planning or centralized coordination.

---

## 9. Determinism and Isolation

Identical `WorldSnapshot` inputs—and even reordered input lists inside raw snapshot dictionaries—yield field-identical canonical `LocalPerception` outputs. Each agent receives its own freshly validated `LocalPerception` instance with zero shared mutable state and zero reliance on wall-clock time or `random`.

---

## 10. Current Dynamic-Obstacle Limitations

Although [`DynamicObstacle`](../src/edgefleet/domain/warehouse.py) exists in the domain package, `RuntimeWorldSnapshot` and `RuntimeWorldSnapshot.to_json_state()` do **not** currently store or deliver dynamic obstacle state. Dynamic obstacle perception is explicitly deferred until authoritative runtime support is introduced in future phases; fabricated dynamic obstacle data is never generated.

---

## 11. Deferred Functionality

Perception establishes observational state only and deliberately defers:
- **3.7:** Multi-agent isolation verification suites.
- **Phase 4–7 & 9:** `GridGraph`, A*/Dijkstra pathfinding, P2P transport & message schemas, collision validation, reservations, negotiation, task allocation, and dynamic obstacle recovery.
