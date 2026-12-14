# EdgeFleet Reproducible Scenario Generation

This document specifies the deterministic scenario-generation layer implemented in [edgefleet.scenarios](../src/edgefleet/scenarios.py) for **Roadmap item 2.4**.

---

## 1. Responsibilities & Boundaries

`edgefleet.scenarios` constructs validated, immutable initial simulation descriptions (`WarehouseScenario`) from:

1. An explicit `WarehouseMap` (for example loaded via [edgefleet.maps](../src/edgefleet/maps.py)).
2. An explicit `ScenarioConfig` including a non-negative integer `seed`.

Scenario generation produces initial configuration data only (`RobotDefinition` spawns and `TaskDefinition` workloads). It does **not** run a simulation clock, initialize mutable runtime agent states, step ticks, assign tasks to robots, or perform pathfinding.

---

## 2. Public API & Versioning

- **`SCENARIO_GENERATOR_VERSION = 1`:** Explicit integer generator version recorded on every `WarehouseScenario.generator_version` so benchmark inputs remain traceable across future generator changes.
- **`ScenarioConfig`:** Frozen Pydantic configuration model (`extra="forbid"`).
- **`WarehouseScenario`:** Frozen, self-validating scenario snapshot (`scenario_id`, `seed`, `generator_version`, `config`, `warehouse_map`, `robots`, `tasks`).
- **`generate_scenario(warehouse_map: WarehouseMap, config: ScenarioConfig) -> WarehouseScenario`:** Deterministic generator entry point.
- **Errors:**
  - `ScenarioGenerationError` (base exception)
  - `ScenarioCapacityError` (insufficient traversable spawn cells or missing pickup/drop-off stations; configuration errors raise Pydantic `ValidationError` on `ScenarioConfig`)

---

## 3. `ScenarioConfig` Fields & Validation

| Field | Type | Default | Constraints / Semantics |
|---|---|---|---|
| `scenario_id` | `ScenarioId` | Required | Valid non-empty, whitespace-free domain identifier |
| `seed` | `StrictInt` | Required | Non-negative integer (`>= 0`; booleans rejected; `0` supported) |
| `robot_count` | `StrictInt` | Required | Number of `RobotDefinition` spawns to generate (`>= 0`) |
| `task_count` | `StrictInt` | Required | Number of `TaskDefinition` items to generate (`>= 0`; `0` allowed) |
| `allow_station_spawns` | `bool` | `True` | Whether station cells (which are traversable) may serve as robot spawns |
| `battery_capacity` | `FiniteFloat` | `100.0` | Positive finite robot battery capacity (`> 0.0`) |
| `initial_battery` | `FiniteFloat` | `100.0` | Non-negative finite starting battery (`<= battery_capacity`) |
| `low_battery_threshold` | `FiniteFloat` | `20.0` | Non-negative finite threshold (`<= battery_capacity`) |
| `max_task_priority` | `StrictInt` | `3` | Inclusive upper bound for generated task priorities `1..max_task_priority` (`>= 1`) |
| `task_arrival_window_ticks` | `SimulationTick` | `0` | Upper bound for `created_at_tick` in `0..task_arrival_window_ticks` (`>= 0`) |

---

## 4. Reproducibility Rules

1. **Isolated PRNG:** `generate_scenario` instantiates a dedicated `random.Random(config.seed)` locally and never reads or mutates Python's global `random` module state.
2. **No Wall-Clock or UUID Dependencies:** No `time.time()`, `datetime.now()`, `uuid4()`, or Python `id()` calls are used.
3. **Stable Candidate Ordering:** Traversable spawn cells are sorted by `(y, x)` before sampling; pickup and drop-off stations are sorted by `station_id` before selection.
4. **Immutable Inputs & Outputs:** Neither `warehouse_map` nor `config` is modified; repeated calls with identical `(warehouse_map, config, generator_version)` yield identical `WarehouseScenario` objects and JSON outputs.
5. **Known Limitation:** Reproducibility holds within the same `SCENARIO_GENERATOR_VERSION` and Python `random.Random` Mersenne Twister implementation across runs; material changes to sampling behavior require incrementing `SCENARIO_GENERATOR_VERSION`.

---

## 5. Robot Placement & Task Generation Rules

- **Robot Placement (`RobotDefinition`):**
  - Candidate cells come from `warehouse_map.cells` where `cell.is_traversable` is `True`.
  - Because stations occupy traversable cells in `WarehouseMap`, `allow_station_spawns=True` allows spawning on any traversable cell (including stations), whereas `allow_station_spawns=False` restricts candidates to non-station traversable cells.
  - `rng.sample(candidate_spawns, config.robot_count)` selects unique in-bounds, obstacle-free coordinates and assigns zero-padded deterministic IDs (`robot-01`, `robot-02`, ...).
  - If `robot_count > len(candidate_spawns)`, `ScenarioCapacityError` is raised without returning a partial scenario.

- **Task Generation (`TaskDefinition`):**
  - When `task_count > 0`, `warehouse_map` must provide at least one pickup station and at least one drop-off station; otherwise `ScenarioCapacityError` is raised.
  - `task_count == 0` is valid (even on stationless maps) and returns `tasks == ()`.
  - Each generated task receives a unique deterministic `TaskId` (`task-01`, `task-02`, ...), selects an actual pickup station and drop-off station (`pickup_location` and `drop_off_location`), assigns `priority` in `1..max_task_priority`, sets `estimated_work` to the Manhattan distance between stations (`>= 1.0`), and leaves tasks unassigned (`TaskDefinition` has no robot ownership).
  - Repeated `(pickup_location, drop_off_location)` pairs across distinct `TaskId`s are allowed for multi-task workloads over fixed station layouts.

---

## 6. Executable Example

```powershell
.\.venv\Scripts\python.exe -c "from pathlib import Path; from edgefleet.domain import ScenarioId; from edgefleet.maps import load_map_from_file; from edgefleet.scenarios import ScenarioConfig, generate_scenario; m = load_map_from_file(Path('examples/maps/warehouse_5x4.json')); s = generate_scenario(m, ScenarioConfig(scenario_id=ScenarioId('demo'), seed=42, robot_count=3, task_count=4)); print(s.warehouse_map.map_id, len(s.robots), len(s.tasks))"
```
