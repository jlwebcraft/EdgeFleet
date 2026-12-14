# EdgeFleet Task Definitions and Runtime Lifecycle

This document describes the task lifecycle transition model, cross-entity consistency rules, and runtime world integration implemented in `src/edgefleet/domain/task.py`, `src/edgefleet/simulation/tasks.py`, and `src/edgefleet/simulation/world.py` for **Roadmap item 2.7** (`ADR-001`, `ADR-004`, `ADR-014`).

---

## 1. `TaskDefinition` vs. `TaskState`

- **`TaskDefinition` (`domain/task.py`):** Immutable static specification of a pickup-and-delivery workload (`task_id`, `pickup_location`, `drop_off_location`, `priority >= 0`, `estimated_work > 0`, `created_at_tick >= 0`).
- **`TaskState` (`domain/task.py`):** Immutable point-in-time lifecycle snapshot (`task_id`, `status: TaskStatus`, `assigned_robot_id`, `ownership_epoch >= 0`, `claim_id`, `created_at_tick >= 0`, `updated_at_tick >= created_at_tick`).
- **`created_at_tick` vs. `updated_at_tick`:** `created_at_tick` preserves when the task becomes eligible in simulation ticks and stays immutable across `with_updates(...)`; `updated_at_tick` tracks the latest valid transition tick.

---

## 2. Lifecycle States and Allowed Transitions

| Status (`TaskStatus`) | Meaning | Permitted Next States | Terminal? |
|---|---|---|---|
| `CREATED` | Task exists in the world with `assigned_robot_id=None`. | `ASSIGNED`, `CANCELLED` | No |
| `ASSIGNED` | Explicitly assigned to caller-supplied `assigned_robot_id`. | `ACCEPTED`, `FAILED`, `CANCELLED` | No |
| `ACCEPTED` | Assigned robot confirmed acceptance of the task. | `IN_PROGRESS`, `FAILED`, `CANCELLED` | No |
| `IN_PROGRESS` | Assigned robot is actively executing pickup/delivery. | `COMPLETED`, `FAILED`, `CANCELLED` | No |
| `COMPLETED` | Task successfully delivered (`assigned_robot_id` retained for history). | *(none)* | Yes |
| `FAILED` | Execution or assignment failed (`assigned_robot_id` retained for history). | *(none)* | Yes |
| `CANCELLED` | Task aborted (`assigned_robot_id=None` if cancelled from `CREATED`; retained otherwise). | *(none)* | Yes |

Any disallowed, cyclic, backwards, or post-terminal transition raises `TaskLifecycleError` without modifying the input snapshot.

---

## 3. Simulation Tick, Assignment, and `ADR-014` Ownership Boundaries

- **Tick semantics:** Transitions use logical integer `SimulationTick` values validated strictly (rejecting `bool`, negative numbers, floats, and strings). Transitions before `created_at_tick` or before `updated_at_tick` are rejected; no wall-clock `time` or `datetime` APIs are used.
- **Explicit assignment (no central allocator):** `transition_task_state(...)` and `RuntimeWorldState.assign_task(task_id, robot_id=...)` record a caller-provided `RobotId`. They never search for nearest robots, score bids, elect owners, or resolve competing claims (deferred to Phase 7).
- **`ADR-014` metadata preservation:** Non-decreasing `ownership_epoch` and optional `claim_id` are validated and preserved, while majority-quorum voting (`TaskOwnershipCertificate`), lease expiry, and post-crash reassignment at `ownership_epoch + 1` remain deliberately unimplemented until Phase 7.

---

## 4. Runtime World Integration, Atomicity, and Event Boundary

- **1:1 Runtime Initialization (`simulation/tasks.py`):** `initialize_tasks(...)` and `initialize_tasks_from_scenario(...)` create canonically sorted `CREATED` `TaskState` tuples matching each `TaskDefinition` and preserving `created_at_tick`. `RuntimeWorldSnapshot` enforces 1:1 `TaskDefinition` / `TaskState` pairing and exposes `find_task`, `get_task`, `iter_tasks`, and serialized `task_states` inside `to_json_state()`.
- **Cross-entity robot/task consistency:**
  - `CREATED -> ASSIGNED` atomically updates both `TaskState` and `RobotState` (`availability=ASSIGNED`, `current_task_id=task_id`), rejecting unknown robots, non-`IDLE` robots, and conflicting task ownership.
  - Active transitions (`ACCEPTED`, `IN_PROGRESS`) verify the matching owner robot holds `current_task_id == task_id` and transition `ASSIGNED -> NAVIGATING` when starting `IN_PROGRESS` (unless overridden).
  - Terminal transitions (`COMPLETED`, `FAILED`, `CANCELLED`) retain `TaskState.assigned_robot_id` for audit traceability while atomically clearing `RobotState.current_task_id = None` (defaulting `ASSIGNED`/`NAVIGATING`/`BLOCKED` robots back to `IDLE`, or honoring an explicit `robot_availability` such as `FAILED`).
- **Atomic rollback (`apply_task_transitions`):** All commands, transition invariants, and robot updates are validated into staged copies before constructing a new immutable `RuntimeWorldSnapshot`; any failure leaves every `TaskState` and `RobotState` unchanged.
- **Stage 6 Event Integration:** `apply_task_transitions(...)` emits deterministic `EventDraft` records (`EventCategory.TASK_UPDATED`, `EventId(f"evt-task-{tick}-{task_id}-{status}")`), leaving finalized `SimulationEvent` numbering (`sim_tick`, `sequence_id`) to `SimulationEngine` Stage 6 (e.g., returned from a Stage 1 `EventInjector`).

---

## 5. Deliberately Deferred Beyond Roadmap 2.7

- Simulator runner and CLI (`2.8`), 2D debug grid visualizer (`2.10`).
- `RobotAgent` local decision loops and autonomous task acceptance/execution (Phases 3–4).
- QUIC/`P2PTransport`, `CollisionChecker`, `ReservationTable`, and `ADR-014` majority-quorum task allocation (Phases 5–7).

---

## 6. Executable Example

```powershell
.\.venv\Scripts\python.exe -c "from pathlib import Path; from edgefleet.domain import RobotId, ScenarioId, TaskId, TaskStatus; from edgefleet.maps import load_map_from_file; from edgefleet.scenarios import ScenarioConfig, generate_scenario; from edgefleet.simulation import RuntimeWorldState; m = load_map_from_file(Path('examples/maps/warehouse_5x4.json')); s = generate_scenario(m, ScenarioConfig(scenario_id=ScenarioId('demo-2-7'), seed=42, robot_count=2, task_count=2)); w = RuntimeWorldState.from_scenario(s); before = w.snapshot; out = w.assign_task(TaskId('task-01'), robot_id=RobotId('robot-01'), at_tick=0); print(before.get_task(TaskId('task-01')).status.value, out.snapshot.get_task(TaskId('task-01')).status.value, out.snapshot.get_robot(RobotId('robot-01')).current_task_id.root)"
```
