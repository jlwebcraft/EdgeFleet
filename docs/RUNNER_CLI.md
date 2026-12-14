# EdgeFleet Bootstrap Simulator Runner and CLI

This document describes the Phase 2 bootstrap scenario runner and command-line interface implemented in `src/edgefleet/runner.py`, `src/edgefleet/cli.py`, and `src/edgefleet/__main__.py` for **Roadmap item 2.8**.

---

## 1. Environment Activation & Entry Points

After installing dependencies from `requirements.lock` and installing EdgeFleet in editable mode (`.\.venv\Scripts\python.exe -m pip install --no-deps -e .`), two equivalent CLI entry points are available inside `.venv`:

- **Installed console script (`pyproject.toml` `[project.scripts]`):** `.\.venv\Scripts\edgefleet.exe` (`edgefleet` when `.venv` is activated).
- **Python module invocation (`__main__.py`):** `.\.venv\Scripts\python.exe -m edgefleet`.

---

## 2. CLI Commands and Flags

### `validate-map`
Validates a versioned warehouse JSON file via `edgefleet.maps.load_map_from_file` and emits deterministic dimension and entity counts:

```powershell
.\.venv\Scripts\edgefleet.exe validate-map --map examples/maps/warehouse_5x4.json
```

### `run`
Validates a map, creates a `ScenarioConfig`, generates a deterministic `WarehouseScenario`, initializes `RuntimeWorldState`, constructs `SimulationEngine` with bootstrap collaborators, executes `--ticks` steps (`>= 0`, where `0` performs an initialization-only run), and prints deterministic canonical JSON:

| Flag | Required | Semantics |
|---|---|---|
| `--map` | Yes | Path to versioned warehouse map JSON file |
| `--scenario-id` | Yes | Non-empty `ScenarioId` string |
| `--seed` | Yes | Explicit non-negative integer seed (never derived from wall-clock time) |
| `--robots` | Yes | Non-negative integer robot count |
| `--tasks` | Yes | Non-negative integer task count |
| `--ticks` | Yes | Non-negative integer step count (`0` = initialization-only) |
| `--no-station-spawns` | No | Disallow spawning robots on station cells |
| `--compact` | No | Emit single-line canonical JSON instead of indented JSON |
| `--debug` (top-level) | No | Print Python traceback for unexpected internal exceptions |

---

## 3. Executable PowerShell Examples

```powershell
.\.venv\Scripts\edgefleet.exe run --map examples/maps/warehouse_5x4.json --scenario-id demo-warehouse --seed 42 --robots 3 --tasks 4 --ticks 10
.\.venv\Scripts\python.exe -m edgefleet run --map examples/maps/warehouse_5x4.json --scenario-id demo-warehouse --seed 42 --robots 3 --tasks 4 --ticks 10 --compact
.\.venv\Scripts\edgefleet.exe render --map examples/maps/warehouse_5x4.json --output $env:TEMP\warehouse.svg --scenario-id demo-visual --seed 42 --robots 3 --tasks 4
```

See [VISUALIZATION.md](VISUALIZATION.md) for all `render` flags, SVG structure, and deterministic state export details.

---

## 4. JSON Result Format (`BootstrapRunResult`)

The runner produces sorted-key canonical JSON (`to_canonical_json()`) containing no wall-clock timestamps, random UUIDs, or local absolute paths:

- **Scope status flags:**
  - `execution_mode`: `"bootstrap_phase2"`
  - `autonomous_agents_active`: `false`
  - `collision_validation_status`: `"not_implemented_bootstrap_only"`
  - `task_allocation_status`: `"not_implemented_bootstrap_only"`
- **Deterministic summary fields:** `scenario_id`, `generator_version`, `seed`, `map_id`, `map_width`, `map_height`, `robot_count`, `robots` (`robot_id`, `position`, `availability`, `health`, `battery_level`, `current_task_id`), `task_count`, `tasks` (`task_id`, `status`, `assigned_robot_id`, `created_at_tick`), `initial_tick`, `requested_ticks`, `completed_steps`, `final_tick`, `emitted_event_count`, and `status` (`"completed"`).

---

## 5. Bootstrap Mode Limitations (Why Robots Do Not Move Yet)

`run` exercises the Phase 2 simulation engine (`RuntimeWorldState`, `EventScheduleQueue`, `SimulationClock`, and `SimulationEngine.step()`) cleanly **without** simulating fake autonomy:

- **No autonomous agents (Phase 3):** `SimulationEngine` runs in bootstrap mode with `agents=()`, so no robot movement proposals or pathfinding (`GridGraph`/A*/Dijkstra, Phase 4) are generated.
- **No P2P networking (Phase 5):** `BootstrapEmptyMessageDeliverer` explicitly delivers `()`.
- **No collision safety claim (Phase 6):** `BootstrapEmptyProposalValidator` accepts only empty proposal tuples (`()`) and explicitly rejects any non-empty `ProposedAction`. It is not a substitute for Phase 6 collision checking and does not claim zero-collision benchmark validation.
- **No central task allocation (Phase 7):** Initial `TaskState`s remain `CREATED` unless altered by explicitly scheduled events.

---

## 6. Error Behavior & Exit Codes

| Exit Code | Condition |
|---|---|
| `0` | Command succeeded (`validate-map` valid or `run` completed all requested ticks) |
| `1` | Missing map file, malformed JSON, schema/map error, invalid seed/count/tick/ID value, capacity error, or simulation step failure (concise message on `stderr`, no traceback without `--debug`) |
| `2` | Invalid or missing CLI flags reported by `argparse` |
