# EdgeFleet 2D Warehouse Grid Visualizer and SVG Export

This document describes the deterministic 2D SVG warehouse visualizer implemented in `src/edgefleet/visualization.py` and exposed via `edgefleet render` for **Roadmap item 2.10**.

---

## 1. Purpose and Supported Inputs

The visualizer provides a dependency-free, deterministic SVG debugging export for warehouse layouts and simulation runtime states without any frontend framework, JS runtime, or plotting dependency:

- **Static warehouse map:** `render_warehouse_svg(warehouse_map)` renders a validated `WarehouseMap`.
- **Runtime snapshot:** `render_warehouse_svg(snapshot=world.snapshot)` (or `render_warehouse_svg(warehouse_map, snapshot=world.snapshot)` after verifying both reference the same warehouse) adds robots, planned paths, and task summaries.
- **File export:** `save_warehouse_svg(output_path, warehouse_map=..., snapshot=..., cell_size=76, create_parents=True)` serializes the SVG in memory first and performs an atomic UTF-8 write using `newline="\n"`, returning `Path(output_path)`. If `create_parents=False` and the parent directory does not exist (or if `output_path` is an existing directory or empty string), `VisualizationError` is raised with no partial file left behind.

---

## 2. SVG Coordinate System and Visual Layout (`ADR-002`)

- **Orientation:** Origin `(0, 0)` is top-left (`GRID_ORIGIN_X`, `GRID_ORIGIN_Y`), `x` increases east/right, and `y` increases south/down (`grid[y][x]`). Non-square maps (e.g. `5x4`, `7x3`) render with exact `(width, height)` pixel spans and numbered column/row axis labels.
- **Layered SVG groups:**
  1. `header` — Map ID, grid dimensions, runtime tick/counts (if supplied), and `ADR-002` orientation note.
  2. `axes` — Column indices (`0..width-1`) and row indices (`0..height-1`).
  3. `warehouse-grid` — Individual grid `<rect>` cells ordered row-major `(y, x)`, contrasting `CellKind.TRAVERSABLE` and `CellKind.OBSTACLE`.
  4. `static-obstacles` — Hatched obstacle blocks carrying `ObstacleId`, `<title>` tooltip, and accessible coordinates.
  5. `stations` — Distinct shapes (`PICKUP`: `P:` triangle; `DROPOFF`: `D:` square) with XML-escaped IDs and labels.
  6. `robot-paths` *(snapshot only, behind robots)* — Non-empty `RobotState.current_path` rendered as dashed `<polyline>` paths + waypoint dots in exact waypoint order (`(x, y)` center points); empty `Path()` entries produce no route overlay.
  7. `robots` *(snapshot only)* — Robots rendered in ascending `RobotId` order at exact cell centers with distinct **non-color** outer glyphs/rings and text codes for every `RobotAvailability` (`IDL`, `ASN`, `NAV`, `BLK`, `CHG`, `FAIL`, `OFF`), plus `RobotHealthStatus` (`ok`, `deg`, `low`, `fail`), battery percentage, and `current_task_id` when assigned.
  8. `legend-and-summary` — Right-hand legend panel with symbol key, map summary, availability/health code key, and (`snapshot` only) sorted `task-summary` rows (`task_id | status | assigned_robot_id`).

---

## 3. Deterministic Serialization Guarantees

- Implemented purely with Python's standard-library `xml.etree.ElementTree` (automatic XML escaping of IDs and labels).
- Canonical ordering for cells (`(y, x)`), obstacles, stations (`station_id`), robots (`RobotId`), and tasks (`TaskId`).
- Zero timestamps, zero random UUIDs, zero memory addresses, and zero local absolute paths inside SVG output; identical inputs produce byte-for-byte identical UTF-8 SVG files across invocations and `PYTHONHASHSEED` values.
- Never mutates input `WarehouseMap` or `RuntimeWorldSnapshot` objects or global `random` state.

---

## 4. CLI Usage (`edgefleet render`)

`edgefleet render` composes `load_map_from_file`, `ScenarioConfig`, `generate_scenario`, `RuntimeWorldState`, and `save_warehouse_svg`:

```powershell
# Static map export
.\.venv\Scripts\edgefleet.exe render --map examples/maps/warehouse_5x4.json --output $env:TEMP\warehouse_static.svg

# Seeded Phase 2 bootstrap snapshot export
.\.venv\Scripts\edgefleet.exe render --map examples/maps/warehouse_5x4.json --output $env:TEMP\warehouse_bootstrap.svg --scenario-id demo-visual --seed 42 --robots 3 --tasks 4
```

Ordinary invalid inputs (missing map, invalid JSON, partial scenario flags without all four of `--scenario-id`/`--seed`/`--robots`/`--tasks`, invalid output path/directory, or capacity failures) exit with status `1` and concise `stderr` diagnostics without tracebacks (unless `--debug` is set).

---

## 5. Bootstrap Limitations & Future Simulation Rendering

Because Phase 3 autonomous agents, Phase 4 path planning, Phase 6 collision checking, and Phase 7 decentralized task allocation are not implemented yet:

- Scenario renders generated through `edgefleet render` reflect initialized bootstrap states (robots `IDLE` at spawn cells, empty `Path()`, tasks `CREATED`) and make no claim of autonomous movement or collision safety.
- Future Phase 3–7 simulation loops can pass any evolved `RuntimeWorldSnapshot` (populated paths, active tasks, failures, charging states) directly into `render_warehouse_svg(snapshot=world.snapshot)` without modifying domain or visualization contracts.
