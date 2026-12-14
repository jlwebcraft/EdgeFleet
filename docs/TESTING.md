# EdgeFleet Phase 2 Testing and Determinism Guide

This document describes the Phase 2 test suite architecture, verification commands, determinism tests, ADR alignment, and remaining deferrals for **Roadmap item 2.9**.

---

## 1. Test-Suite Organization

```text
tests/
├── test_package.py                     # Package version and importability
├── test_config.py                      # Environment loading and secret-safe config (1.9)
├── test_maps.py                        # Versioned JSON warehouse-map loader & schema checks (2.3)
├── test_scenarios.py                   # Seeded scenario generation & capacity invariants (2.4)
├── test_runner.py                      # Deterministic bootstrap runner & collaborators (2.8)
├── test_cli.py                         # Argument validation & subprocess CLI entry points (2.8)
├── test_determinism.py                 # Cross-process PYTHONHASHSEED repeatability tests (2.9)
├── domain/
│   ├── test_identifiers.py             # Nominal IDs, normalization, FrozenJsonMap, FiniteFloat
│   ├── test_geometry.py                # GridCoord, row/col indexing, MovementDirection, WAIT cost
│   ├── test_warehouse.py               # WarehouseMap, cells, obstacles, stations, DynamicObstacle
│   ├── test_robot.py                   # Footprint, RobotDefinition, RobotState, with_updates
│   ├── test_task.py                    # TaskDefinition, TaskState, ALLOWED_TASK_TRANSITIONS
│   ├── test_navigation.py              # Path 4-connected continuity & empty/no-path distinction
│   ├── test_reservation.py             # VertexReservation, EdgeReservation, ADR-011 pre-tick TTL
│   ├── test_messaging.py               # MessageEnvelope immutability, TTL, strict fields
│   ├── test_timing.py                  # SimulationTimeContract & strict tick validation
│   └── test_events.py                  # SimulationEvent sort_key & tick/sequence validation
└── simulation/
    ├── test_clock.py                   # SimulationClock strict +1 ticks & zero wall-clock imports
    ├── test_event_schedule.py          # EventScheduleQueue deterministic ordering & rejection rules
    ├── test_engine.py                  # Six-stage pipeline, causality, and Stages 1-6 failure bounds
    ├── test_robot_runtime.py           # Robot fleet init, pose/battery/path updates, Stage 4 delegation
    └── test_task_runtime.py            # Task world integration, cross-entity coupling, atomic rollback
```

---

## 2. Running Tests & Quality Gates (Windows PowerShell)

All commands run inside the isolated `.venv` Python interpreter:

```powershell
# Complete test suite
.\.venv\Scripts\python.exe -m pytest -ra

# Focused suites by subsystem
.\.venv\Scripts\python.exe -m pytest -q tests/domain/
.\.venv\Scripts\python.exe -m pytest -q tests/test_maps.py tests/test_scenarios.py
.\.venv\Scripts\python.exe -m pytest -q tests/simulation/
.\.venv\Scripts\python.exe -q tests/test_runner.py tests/test_cli.py tests/test_determinism.py

# Static analysis & dependency integrity
.\.venv\Scripts\python.exe -m ruff format --check .
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m mypy src tests
.\.venv\Scripts\python.exe -m pip check
```

---

## 3. Determinism & `PYTHONHASHSEED` Verification

- **No wall-clock or global PRNG leakage:** Source AST checks assert that core clock, event queue, runner, CLI, robot runtime, and task lifecycle modules never import `time`, `datetime`, `random`, or `uuid`. Scenario generation uses an isolated `random.Random(config.seed)` instance and preserves global `random` state.
- **Canonical ordering:** `WarehouseMap.cells`, `RuntimeWorldSnapshot.robots`, `RuntimeWorldSnapshot.task_definitions`, `RuntimeWorldSnapshot.task_states`, `SimulationEngine` agent execution (`RobotId` order), inbox sorting, and `SimulationEvent.sort_key` avoid hash-randomized set/dict iteration order.
- **Cross-process verification (`tests/test_determinism.py`):** Spawns separate Python subprocesses via `sys.executable` under `PYTHONHASHSEED=1`, `42`, and `999` running both full world/task/`SimulationEngine` workflows and CLI `python -m edgefleet run` commands, verifying byte-identical canonical JSON without absolute paths or timestamps.
- **PRNG scope limitation:** Scenario repeatability rests on CPython's seeded Mersenne Twister (`random.Random(seed)`) within the tested Python `3.11`–`3.13` baseline; identical outputs across unverified future CPython versions are not claimed.

---

## 4. CI Matrix & Alignment with Accepted ADRs

[EdgeFleet CI](../.github/workflows/ci.yml) runs `pip check`, `ruff format --check .`, `ruff check .`, `mypy src tests`, and `pytest -ra` on both `ubuntu-latest` and `windows-latest` across Python `3.11`, `3.12`, and `3.13`.

| ADR | Verified Regression Invariants |
|---|---|
| `ADR-001` | Six-stage ordering, identical frozen `WorldSnapshot`, Stage 1–5 rollback, post-commit Stage 6 halt latch |
| `ADR-002` | Top-left `(0, 0)` `GridCoord(x, y)`, `[y][x]` alignment, 4-connected `Path` continuity, explicit `WAIT` cost |
| `ADR-003` | `1x1` `SingleCellFootprint` occupancy, static obstacle/cell parity, station traversability |
| `ADR-004` | Strict `SimulationTick` (`>= 0`, bool rejected), `+1` clock progression, deterministic sorting |
| `ADR-007` | Versioned `MessageEnvelope`, causal `deliver_tick >= sim_tick + 1`, `FrozenJsonMap` immutability |
| `ADR-011` | `VertexReservation` + canonical `UndirectedEdge` swap keys + exclusive `expires_at_tick` TTL rules |
| `ADR-014` | Non-decreasing `ownership_epoch` preservation and explicit assignment (quorum protocols deferred to Phase 7) |

---

## 5. Known Gaps and Future-Phase Deferrals

- **Coverage percentage metric:** Code-coverage percentages are intentionally not claimed because no separate coverage plugin was added to `requirements.lock`.
- **Deliberately deferred to future milestones:**
  - 2D debug grid visualizer (`2.10`).
  - `RobotAgent` decision loops, perception, and local state snapshots (Phase 3).
  - `GridGraph`, Dijkstra, A*, and dynamic rerouting (Phase 4).
  - QUIC/`P2PTransport`, network fault injection, `CollisionChecker`, `ReservationTable`, and `ADR-014` majority-quorum task ownership (Phases 5–7).
  - Edge ML models, FastAPI, MQTT, PostgreSQL/Redis persistence, and Next.js dashboard (Phases 8–14).
