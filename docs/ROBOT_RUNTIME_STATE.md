# EdgeFleet Robot Runtime Initialization and World State

This document describes the robot runtime initialization, validated state replacement, and immutable runtime world-state adapters implemented in `src/edgefleet/simulation/` for **Roadmap item 2.6** (`ADR-001`, `ADR-002`, `ADR-003`, `ADR-004`).

---

## 1. Scenario-to-Runtime Initialization Flow (`simulation/robots.py`)

- **`initialize_robots_from_scenario(scenario, *, initial_tick=0)`** and **`initialize_robots(definitions, *, warehouse_map, initial_tick=0)`** convert validated `RobotDefinition` records into immutable `RobotState` snapshots without mutating the source `WarehouseScenario` or `WarehouseMap`.
- **Canonical initial values:**
  - `robot_id`: preserved from `RobotDefinition.robot_id`.
  - `position`: `RobotDefinition.initial_position`.
  - `footprint`: `RobotDefinition.footprint` (`SingleCellFootprint` `1x1` default per `ADR-003`).
  - `battery_level` & `battery_capacity`: `initial_battery` and `battery_capacity` from `RobotDefinition`.
  - `health`: `RobotHealthStatus.HEALTHY`.
  - `availability`: `RobotAvailability.IDLE`.
  - `current_task_id`: `None` (no task assignment during initialization).
  - `current_path`: `Path()` (explicit empty/unavailable path).
  - `state_version`: `0`.
  - `updated_at_tick`: validated `initial_tick` (`0` default).
- **Deterministic ordering:** Returned tuples are always ordered strictly by ascending `RobotId`.
- **Rejection rules (`RobotInitializationError`):** Rejects duplicate `RobotId`s, overlapping/duplicate spawn cells, out-of-bounds spawn coordinates, non-traversable cells, invalid `RobotDefinition`s, and non-strict ticks without partially initializing the fleet.

---

## 2. Runtime World State Representation (`simulation/world.py`)

- **`RuntimeWorldSnapshot` (immutable Pydantic `BaseModel`):** Holds:
  - Optional `scenario_id`, current logical `sim_tick` (`>= 0`), validated `warehouse_map: WarehouseMap`, canonically sorted `robots: tuple[RobotState, ...]`, and read-only `task_definitions: tuple[TaskDefinition, ...]` used strictly to verify task references.
  - Deterministic lookup/iteration helpers: `robot_ids`, `task_ids`, `find_robot(robot_id)`, `get_robot(robot_id)`, `iter_robots()`, `get_task_definition(task_id)`, and `to_json_state()`.
- **`RuntimeWorldState`:** Holds the current immutable `RuntimeWorldSnapshot` and exposes copy-on-write state replacement via `from_scenario(...)` and `from_definitions(...)`.

---

## 3. Robot State Fields and Validation Rules

- **Pose & Map Validation:** Positions use top-left origin `GridCoord(x, y)` mapped to row-major `grid[y][x]` (`ADR-002`). Proposed positions and occupied footprint cells must stay within `WarehouseMap` bounds and occupy statically traversable cells (`warehouse_map.is_traversable`). Negative coordinates fail `GridCoord` validation.
- **Battery Validation & Units:** Battery levels remain finite floats (`FiniteFloat`) constrained by `0.0 <= battery_level <= battery_capacity`. Booleans, `NaN`, `Inf`, negative values, and over-capacity values are rejected. No movement energy-consumption formula or wall-clock charge rate is assumed.
- **Current Task Reference:** `current_task_id` (`TaskId | None`) must match a `TaskDefinition` present in the scenario/world when non-`None`. Unknown `TaskId`s are rejected (`RobotStateUpdateError`). `RobotAvailability.IDLE` forbids an active `current_task_id`. Passing `current_task_id=None` on `RobotStateUpdate` explicitly clears the reference; omitting `current_task_id` preserves the existing value.
- **Path Representation:** `RobotState.current_path` uses `edgefleet.domain.navigation.Path`. An empty/absent path is represented by `Path()` (`waypoints == ()`, `total_cost == 0.0`, `is_empty is True`, `is_available is False`). Non-empty paths enforce 4-connected waypoint continuity (zero diagonals), finite non-negative `total_cost`, and in-world `WarehouseMap` traversability across all waypoints.
- **Availability & Health:** `RobotAvailability` (`idle`, `assigned`, `navigating`, `blocked`, `charging`, `failed`, `offline`) and `RobotHealthStatus` (`healthy`, `degraded`, `low_battery`, `failed`) remain independent fields validated via `RobotState.with_updates(...)` (never unvalidated `model_copy(update=...)`). When `availability` changes inside `build_updated_robot_state(...)` or coupled `RuntimeWorldSnapshot.apply_task_transitions(...)`, `transition_robot_availability(...)` enforces the single authoritative graph in `ALLOWED_ROBOT_AVAILABILITY_TRANSITIONS` (`IDLE -> {ASSIGNED, CHARGING, FAILED, OFFLINE}`, `ASSIGNED -> {NAVIGATING, BLOCKED, IDLE, FAILED, OFFLINE}`, `NAVIGATING -> {BLOCKED, CHARGING, IDLE, FAILED, OFFLINE}`, `BLOCKED -> {NAVIGATING, ASSIGNED, CHARGING, IDLE, FAILED, OFFLINE}`, `CHARGING -> {IDLE, FAILED, OFFLINE}`, `FAILED -> {IDLE, OFFLINE}`, `OFFLINE -> {IDLE, FAILED}`), monotonic ticks, and explicit `IDLE` task release (same-state updates continue cleanly without availability-transition rejection).
  - **Lifecycle rationale:** `OFFLINE -> FAILED` allows a reconnecting robot snapshot to be classified as `FAILED` without falsely marking it `IDLE` first; `CHARGING -> ASSIGNED` is excluded so a robot returns to `IDLE` before a new assignment; `NAVIGATING -> ASSIGNED` is excluded so a navigating robot transitions through `BLOCKED` or `IDLE` prior to subsequent assignment.

---

## 4. Atomic Batch Updates and Collision Boundary

- **`RobotStateUpdate`:** Immutable patch descriptor rejecting explicit `None` on non-nullable fields (`position`, `battery_level`, `battery_capacity`, `health`, `availability`, `current_path`, `updated_at_tick`) while allowing explicit `current_task_id=None` to clear a task reference.
- **Atomic Batches:** `apply_state_updates(...)` / `apply_validated_updates(...)` reject duplicate `robot_id`s, unknown robots, disallowed availability transitions (`RobotStateUpdateError`), backward `updated_at_tick`, and invalid field/map constraints, staging all replacement `RobotState` instances before swapping the `RuntimeWorldSnapshot`. Any error leaves the prior snapshot untouched.
- **`SimulationEngine` Integration:** `RuntimeWorldState` implements `WorldSnapshotProvider.capture_world_state(tick)` and `AtomicStateApplicator.apply_tick(tick, accepted_actions, outbound_messages)`, committing Stage 5 accepted moves/waits together with `sim_tick = tick + 1`.
- **Collision Validation Boundary:** `RuntimeWorldState` and `RuntimeWorldSnapshot` do **not** implement inter-robot collision detection or pick winners when multiple robots propose the same destination. Movement conflict checks remain strictly delegated to the injected Stage 4 `ProposalValidator` (both inside `SimulationEngine.step()` and via `RuntimeWorldState.validate_and_apply_proposals(..., validator=...)`).

---

## 5. Deliberately Deferred Beyond Roadmap 2.6–2.7

- Task lifecycle transitions and cross-entity task coupling are documented in [TASK_LIFECYCLE.md](TASK_LIFECYCLE.md).
- Simulator CLI/runner (`2.8`) and 2D debug grid visualizer (`2.10`).
- `RobotAgent` local decision cycles, perception, intent, snapshots, and availability transitions (`3.1`–`3.5`; autonomous cycle isolation in `3.6`–`3.7`).
- `GridGraph`, Dijkstra, A*, and dynamic rerouting (Phase 4).
- QUIC/`P2PTransport`, `CollisionChecker`, `ReservationTable`, and decentralized task ownership (Phases 5–7).

---

## 6. Executable Example (Initialized from Task 2.4 Scenario)

```powershell
.\.venv\Scripts\python.exe -c "from pathlib import Path; from edgefleet.domain import ScenarioId; from edgefleet.maps import load_map_from_file; from edgefleet.scenarios import ScenarioConfig, generate_scenario; from edgefleet.simulation import RuntimeWorldState; m = load_map_from_file(Path('examples/maps/warehouse_5x4.json')); s = generate_scenario(m, ScenarioConfig(scenario_id=ScenarioId('demo-2-6'), seed=42, robot_count=2, task_count=2)); w = RuntimeWorldState.from_scenario(s); print(w.sim_tick, [r.robot_id.root for r in w.iter_robots()], all(r.current_path.is_empty for r in w.iter_robots()))"
```
