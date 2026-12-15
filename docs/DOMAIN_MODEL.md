# EdgeFleet Domain Model

This document describes the typed, runtime-validated Python domain layer implemented under `src/edgefleet/domain/` for **Roadmap items 2.1 and 2.2**.

---

## 1. Purpose of the Domain Layer

The domain layer provides pure, immutable, validated data models and value objects shared across future EdgeFleet subsystems while preserving the three-plane architectural boundaries defined in [ARCHITECTURE.md](ARCHITECTURE.md):

- **No central fleet controller:** Domain models carry data and local invariants only; they never route paths, resolve peer conflicts, or centrally allocate tasks.
- **No simulation engine execution loop:** Models capture static scenario definitions and point-in-time immutable snapshots (replaced via validated helpers such as `with_updates(...)` or `ModelClass.model_validate(...)`), leaving tick execution and safety invariant enforcement to Phase 2 (`2.5`)+.
- **No observability coupling:** Models remain independent of FastAPI, MQTT, PostgreSQL, Redis, and Next.js while supporting deterministic JSON serialization.

---

## 2. Module Organization

```text
src/edgefleet/domain/
├── __init__.py       # Public domain exports (__all__)
├── identifiers.py    # Nominal ID types, finite float validation, FrozenJsonMap / FrozenJsonField
├── timing.py         # SimulationTick, PositiveSimulationTick, SimulationTimeContract (ADR-004)
├── geometry.py       # GridCoord (row/col conversion) and MovementDirection (ADR-002)
├── warehouse.py      # CellKind, Cell, obstacles, stations, WarehouseMap
├── robot.py          # FootprintModel, SingleCellFootprint, RobotDefinition, RobotState
├── task.py           # TaskStatus, TaskDefinition, TaskState
├── navigation.py     # Path (4-connected waypoint sequence and empty/no-path representation)
├── reservation.py    # UndirectedEdge, normalize_edge, VertexReservation, EdgeReservation
├── messaging.py      # MessageType, MessageEnvelope (ADR-007 domain envelope)
└── events.py         # EventCategory, SimulationEvent (ADR-001, ADR-004)
```

Dependencies form a strict directed acyclic graph (`identifiers` / `geometry` at the base, consumed by entity modules, re-exported in `__init__.py`), avoiding circular imports.

---

## 3. Model Relationship Overview

```mermaid
classDiagram
    class GridCoord {
        +int x
        +int y
        +manhattan_distance(other) int
    }
    class WarehouseMap {
        +MapId map_id
        +int width
        +int height
        +tuple~Cell~ cells
        +tuple~StaticObstacle~ static_obstacles
        +tuple~Station~ pickup_stations
        +tuple~Station~ drop_off_stations
    }
    class Cell {
        +GridCoord coord
        +CellKind kind
        +bool is_traversable
    }
    class StaticObstacle {
        +ObstacleId obstacle_id
        +GridCoord position
    }
    class Station {
        +StationId station_id
        +GridCoord position
        +StationType station_type
    }
    class RobotDefinition {
        +RobotId robot_id
        +GridCoord initial_position
        +float battery_capacity
        +float initial_battery
    }
    class RobotState {
        +RobotId robot_id
        +GridCoord position
        +SingleCellFootprint footprint
        +float battery_level
        +RobotAvailability availability
        +TaskId current_task_id
        +Path current_path
        +int state_version
        +int updated_at_tick
    }
    class TaskDefinition {
        +TaskId task_id
        +GridCoord pickup_location
        +GridCoord drop_off_location
        +int priority
        +float estimated_work
    }
    class TaskState {
        +TaskId task_id
        +TaskStatus status
        +RobotId assigned_robot_id
        +int ownership_epoch
        +ClaimId claim_id
        +int created_at_tick
        +int updated_at_tick
    }
    class Path {
        +tuple~GridCoord~ waypoints
        +float total_cost
        +bool is_empty
    }
    class VertexReservation {
        +ReservationId reservation_id
        +RobotId owner_id
        +GridCoord cell
        +int tick
        +int expires_at_tick
    }
    class EdgeReservation {
        +ReservationId reservation_id
        +RobotId owner_id
        +GridCoord from_cell
        +GridCoord to_cell
        +int tick
        +UndirectedEdge canonical_edge
    }
    class MessageEnvelope {
        +int schema_version
        +MessageId message_id
        +RobotId sender_id
        +int sim_tick
        +int sequence_number
        +int expires_at_tick
        +MessageType message_type
    }
    class SimulationEvent {
        +EventId event_id
        +int sim_tick
        +int sequence_id
        +EventCategory category
        +str entity_id
    }

    WarehouseMap "1" *-- "many" Cell
    WarehouseMap "1" *-- "many" StaticObstacle
    WarehouseMap "1" *-- "many" Station
    Cell --> GridCoord
    StaticObstacle --> GridCoord
    Station --> GridCoord
    RobotDefinition --> GridCoord
    RobotState --> GridCoord
    TaskDefinition --> GridCoord
    Path --> GridCoord
    VertexReservation --> GridCoord
    EdgeReservation --> GridCoord
```

---

## 4. Identifiers and Value Objects

### Typed Identifiers (`identifiers.py`)

`DomainIdentifier` subclasses (`RobotId`, `TaskId`, `MapId`, `StationId`, `ObstacleId`, `MessageId`, `EventId`, `ReservationId`, `ConfigurationId`, `ClaimId`) are frozen Pydantic `RootModel[str]` value objects:

- **Nominal separation:** Different identifier classes cannot be mixed accidentally (neither statically in `mypy --strict` nor at runtime validation).
- **Normalization & character policy:** Outer whitespace is stripped; blank strings, internal whitespace, non-printable/control characters, and non-string types (`int`, `bool`, `None`, `float`) are rejected.
- **Deterministic ordering:** Same-type identifiers support `<`, `<=`, `>`, `>=` by lexicographical string value (`ADR-004` deterministic tie-breaking).

### Deep Immutability & JSON Payloads (`FrozenJsonMap`, `FrozenJsonField`, `FiniteFloat`)

- `FiniteFloat` rejects booleans, `NaN`, and `+/-Inf`.
- `FrozenJsonMap` (used via `FrozenJsonField` for ergonomic typed dict/sequence inputs) recursively validates string-keyed mappings, stores entries inside `types.MappingProxyType` and `tuple` collections, rejects non-finite floats, and serializes cleanly to standard JSON via `to_dict()` / Pydantic custom schema serialization.

### Grid Coordinates, Matrix Indexing, and Movement Directions (`geometry.py`)

- `GridCoord(x, y)` enforces strict non-negative integers (`StrictInt >= 0`), rejecting floats and booleans, with no arbitrary global maximum bound (`WarehouseMap` owns map-dependent upper bounds).
- Origin is top-left `(0, 0)` with `x` increasing east/right and `y` increasing south/down (`ADR-002`).
- `to_row_col()` returns `(self.y, self.x)` and `GridCoord.from_row_col(row, col)` constructs `GridCoord(x=col, y=row)`, keeping public `(x, y)` coordinates aligned with internal `grid[row][col] == grid[y][x]` storage.
- Lexicographical `(x, y)` comparison operators provide total ordering (`ADR-011`).
- `MovementDirection` defines exactly five discrete actions (`ADR-002`, zero diagonal movement):
  - `NORTH` `(0, -1)`, `EAST` `(1, 0)`, `SOUTH` `(0, 1)`, `WEST` `(-1, 0)` (`CARDINAL_DIRECTIONS` deterministic neighbor order; uniform spatial cost `1.0`), and stationary `WAIT` `(0, 0)`.
  - Every action consumes `tick_cost == 1` logical simulation tick; `step_cost(wait_cost=...)` returns `1.0` for cardinals and requires an explicit non-negative finite `wait_cost` for `WAIT` rather than assuming `1.0`.
  - `GridCoord.step(direction)` returns the displaced coordinate (validating `>= 0` non-negative bounds).

### Units and Logical Simulation Time (`timing.py`)

- **Domain units:**
  - Coordinates: zero-based abstract grid-cell indices (`x`, `y`).
  - Robot footprint: abstract grid-cell count (`1` cell = one robot width plus operational clearance; no metres/cm assumptions).
  - Cardinal movement cost: `1.0` movement-cost unit per cardinal step (`WAIT` path penalty configured separately).
  - Simulation time: non-negative integer logical ticks starting at `0`, advancing by `+1` only after Stage 5/6 (`ADR-001`, `ADR-004`). `WAIT` consumes `1` logical tick.
  - Optional `tick_duration_s`: strictly positive finite seconds per simulated tick (`> 0.0`), used strictly for reporting conversion via `SimulationTimeContract.ticks_to_seconds(...)` without introducing wall-clock dependencies.
  - Battery: floating-point energy units constrained by `0.0 <= battery_level <= battery_capacity` (finite, non-negative).
- `SimulationTick` (`StrictInt >= 0`) and `PositiveSimulationTick` (`StrictInt >= 1`) unify tick validation across `DynamicObstacle`, `RobotState`, `TaskDefinition`, `TaskState`, `VertexReservation`, `EdgeReservation`, `MessageEnvelope`, `SimulationEvent`, and `SimulationTimeContract`.

---

## 5. Warehouse Map and Spatial Entities (`warehouse.py`)

- **Immutable definitions:** `Cell`, `StaticObstacle`, `Station`, and `WarehouseMap` represent fixed scenario layout definitions. `DynamicObstacle` models an immutable snapshot of a dynamic obstruction with non-negative `activated_at_tick` and optional `expires_at_tick > activated_at_tick`.
- **Single source of cell traversability:** `Cell.kind` (`CellKind.TRAVERSABLE` or `CellKind.OBSTACLE`) is canonical; `Cell.is_traversable` is a computed property (`kind is CellKind.TRAVERSABLE`), preventing contradictory boolean flags.
- **`WarehouseMap` invariants:**
  - Positive `width >= 1`, `height >= 1`, with complete coverage (`len(cells) == width * height`), unique coordinates, all inside `[0, width) x [0, height)`.
  - Canonical row-major `(y, x)` storage matching `ADR-002` `grid[y][x]` indexing (`cell_at(coord)`).
  - `StaticObstacle` positions match `CellKind.OBSTACLE` cells 1:1 with unique `ObstacleId`s.
  - `pickup_stations` (`StationType.PICKUP`) and `drop_off_stations` (`StationType.DROPOFF`) have globally unique `StationId`s and distinct coordinates located strictly on traversable cells.

---

## 6. Robot Definition and State (`robot.py`)

- **Footprint contract (`FootprintModel`, `SingleCellFootprint`):** `FootprintModel` defines `@property cell_count -> int` and `occupied_cells(position: GridCoord) -> frozenset[GridCoord]`. The MVP default `SingleCellFootprint` is an immutable `BaseModel` with `cell_count = 1` returning `frozenset({position})` per `ADR-003` (extensible to multi-cell footprints later without rewriting collision interfaces).
- **Immutable definition (`RobotDefinition`):** Static configuration (`robot_id`, `initial_position`, `footprint: SingleCellFootprint`, `battery_capacity > 0`, `0 <= initial_battery <= battery_capacity`, `0 <= low_battery_threshold <= battery_capacity`) under `ADR-003` `1x1` cell occupancy.
- **State snapshot (`RobotState`):** Immutable point-in-time snapshot (`robot_id`, `position`, `footprint`, `0 <= battery_level <= battery_capacity`, `RobotHealthStatus`, `RobotAvailability`, `current_task_id`, `current_path`, `state_version >= 0`, `updated_at_tick >= 0`), with `occupied_cells()` delegating to `footprint`.
- **Validated snapshot replacement:** Replace `RobotState` via `state.with_updates(...)` (or `RobotState.model_validate({**state.model_dump(), ...})` for mapping-based updates), which preserves unchanged values, validates updated fields, enforces `extra="forbid"`, and re-runs cross-field invariants. Never use Pydantic `model_copy(update=...)` for domain state changes because it skips all field and model validators.
- Supported `RobotAvailability` states: `idle`, `assigned`, `navigating`, `blocked`, `charging`, `failed`, `offline` (`FR-008`). An `idle` snapshot cannot retain an active `current_task_id`.
- **Validated availability transitions (`ALLOWED_ROBOT_AVAILABILITY_TRANSITIONS`, `is_robot_availability_transition_allowed`, `transition_robot_availability`, `RobotLifecycleError`):** Enforce the authoritative availability transition graph (`IDLE -> {ASSIGNED, CHARGING, FAILED, OFFLINE}`, `ASSIGNED -> {NAVIGATING, BLOCKED, IDLE, FAILED, OFFLINE}`, `NAVIGATING -> {BLOCKED, CHARGING, IDLE, FAILED, OFFLINE}`, `BLOCKED -> {NAVIGATING, ASSIGNED, CHARGING, IDLE, FAILED, OFFLINE}`, `CHARGING -> {IDLE, FAILED, OFFLINE}`, `FAILED -> {IDLE, OFFLINE}`, `OFFLINE -> {IDLE, FAILED}`), monotonic `updated_at_tick`, `+1` `state_version` increments, Pydantic snapshot reconstruction, and explicit `current_task_id=None` release when returning to `IDLE`.
  - `OFFLINE -> FAILED` allows a reconnecting robot state to be classified as `FAILED` without falsely marking it `IDLE` first.
  - `CHARGING -> ASSIGNED` is intentionally excluded; a robot must return to `IDLE` before receiving a new assignment.
  - `NAVIGATING -> ASSIGNED` is intentionally excluded from this lifecycle contract; a navigating robot enters `BLOCKED` or `IDLE` through the defined transitions before a subsequent assignment.

---

## 7. Task Definition and Lifecycle (`task.py`)

- **Immutable definition (`TaskDefinition`):** `task_id`, `pickup_location: GridCoord`, `drop_off_location: GridCoord`, `priority >= 0`, `estimated_work > 0` (finite), and `created_at_tick >= 0`.
- **State snapshot (`TaskState`):** Immutable lifecycle snapshot (`status: TaskStatus`, `assigned_robot_id`, `ownership_epoch >= 0`, `claim_id: ClaimId | None`, `created_at_tick >= 0`, `updated_at_tick >= created_at_tick`).
- **Validated transitions (`transition_task_state`, `ALLOWED_TASK_TRANSITIONS`):** Enforce valid DAG lifecycle moves (`CREATED -> ASSIGNED -> ACCEPTED -> IN_PROGRESS -> COMPLETED`, plus cancellation/failure paths), terminal immutability (`TERMINAL_TASK_STATUSES`), monotonic `updated_at_tick >= created_at_tick`, and explicit `assigned_robot_id` requirements without central robot selection. See [TASK_LIFECYCLE.md](TASK_LIFECYCLE.md).
- **Validated snapshot replacement:** Replace `TaskState` via `state.with_updates(...)` (or `TaskState.model_validate({**state.model_dump(), ...})`). Do not use `model_copy(update=...)` because it bypasses enum, integer-bound, and lifecycle-consistency validation.
- Supported `TaskStatus` states: `created`, `assigned`, `accepted`, `in_progress`, `completed`, `failed`, `cancelled` (`FR-026`).
- Lifecycle consistency: `created` forbids `assigned_robot_id`; `assigned`, `accepted`, and `in_progress` require `assigned_robot_id`. Future `ADR-014` quorum certificates and lease managers plug into `ownership_epoch` and `claim_id` in Phase 7 without altering `TaskId`.

---

## 8. Path Representation (`navigation.py`)

- `Path(waypoints: tuple[GridCoord, ...], total_cost: FiniteFloat)` represents an immutable planned or executed waypoint sequence.
- **Empty/unavailable distinction:** `Path()` (`waypoints == ()`, `is_empty == True`, `is_available == False`) represents no available route and enforces `total_cost == 0.0`.
- **4-connected continuity:** Non-empty `Path` instances validate that every consecutive waypoint pair satisfies `manhattan_distance <= 1` (`ADR-002` cardinal moves plus wait-in-place), rejecting diagonal or teleport jumps.

---

## 9. Vertex and Edge Reservations (`reservation.py`)

Aligned with `ADR-011`:

- **`VertexReservation`:** Reserves `(cell, tick)` for `owner_id` (also used for stationary/waiting robots; waiting produces no edge reservation).
- **`UndirectedEdge` & `normalize_edge(from_cell, to_cell)`:** Enforces distinct, 4-connected neighbor endpoints (`manhattan_distance == 1`, rejecting zero-length edges) and canonicalizes `(min(a, b), max(a, b))` in `GridCoord(x, y)` order.
- **`EdgeReservation`:** Preserves directed `(from_cell, to_cell)` alongside `canonical_edge` and symmetric `conflict_key == (UndirectedEdge, tick)` so `A -> B` and `B -> A` at the same `tick` map identically.
- **Tick and expiry semantics:**
  - `tick` is the reserved simulation tick (`VertexReservation`: target occupancy tick; `EdgeReservation`: transition arrival tick for `[tick - 1, tick]`).
  - `created_at_tick` (optional) is the originating tick at which the claim was created (`created_at_tick <= tick`).
  - `expires_at_tick` is an **exclusive** upper bound matching `ADR-011`'s `min(reserved_tick + 1, created_tick + reservation_ttl)`: a reservation is active while `current_tick < expires_at_tick` and expired/purged when `current_tick >= expires_at_tick`.
  - When `created_at_tick` is explicitly provided, `created_at_tick <= tick` and `expires_at_tick > created_at_tick` are enforced symmetrically for both vertex and edge reservations, allowing pre-tick TTL deadlines (`expires_at_tick <= tick`) when `reservation_ttl` is shorter than the lookahead horizon. When `created_at_tick` is omitted (`None`), `expires_at_tick > tick` is required so ambiguous zero/negative-TTL claims cannot bypass validation. (Any `expires_at_tick <= tick + 1` cap and expiration-scheduler purging remain Phase 6 `ReservationTable` concerns.)

---

## 10. Message Domain Representation (`messaging.py`)

Aligned with `ADR-007`:

- `MessageType` enumerates `state`, `intent`, `reservation`, `negotiation`, `task_claim`, `heartbeat`, and `ack`.
- `MessageEnvelope` enforces `schema_version >= 1` (`StrictInt`), `message_id: MessageId`, `sender_id: RobotId`, `sim_tick >= 0`, `sequence_number >= 0`, `expires_at_tick > sim_tick`, `message_type`, and deeply immutable finite-float-checked `payload: FrozenJsonMap`.

---

## 11. Simulation Events (`events.py`)

Aligned with `ADR-001` and `ADR-004`:

- `EventCategory` covers `simulation_started`, `simulation_stepped`, `robot_moved`, `robot_waited`, `robot_state_changed`, `collision_detected`, `action_rejected`, `task_updated`, `obstacle_updated`, `message_delivered`, and `fault_injected`.
- `SimulationEvent` carries `event_id: EventId`, `sim_tick >= 0`, `sequence_id >= 0`, `category`, optional normalized `entity_id`, and `data: FrozenJsonMap`, exposing deterministic `sort_key` without any wall-clock time dependency.

---

## 12. Relationship to Accepted ADRs

| ADR | Alignment in `src/edgefleet/domain/` |
|---|---|
| `ADR-001` | Discrete integer ticks and immutable pre/post-tick snapshot design (`RobotState`, `TaskState`, `SimulationEvent`) |
| `ADR-002` | Top-left `(0, 0)` `GridCoord(x, y)`, row-major `[y][x]` map indexing, Manhattan distance, 4-connected `Path` continuity |
| `ADR-003` | Single-cell (`1x1`) occupancy assumptions for `RobotDefinition`, `StaticObstacle`, `DynamicObstacle`, and `WarehouseMap` |
| `ADR-004` | Wall-clock-free `sim_tick` fields, lexicographical ID ordering, deterministic `SimulationEvent.sort_key` |
| `ADR-007` | `MessageEnvelope` schema version, identity, sender, tick, sequence, TTL, type, and strict JSON-safe payload validation |
| `ADR-011` | Dual `VertexReservation` and symmetric `EdgeReservation` / `UndirectedEdge` conflict keys |
| `ADR-014` | Non-negative `ownership_epoch`, optional `claim_id`, and `ConfigurationId` compatible with future majority-quorum ownership |

---

## 13. Deferred to Later Phases

The following remain intentionally unimplemented after Roadmap `2.1`–`2.7` (external JSON map loading is in `edgefleet.maps` / [MAP_FORMAT.md](MAP_FORMAT.md); reproducible scenario generation is in `edgefleet.scenarios` / [SCENARIO_GENERATION.md](SCENARIO_GENERATION.md); clock, six-stage orchestration, robot/world runtime state, and task lifecycle management are in `edgefleet.simulation` / [SIMULATION_ENGINE.md](SIMULATION_ENGINE.md), [ROBOT_RUNTIME_STATE.md](ROBOT_RUNTIME_STATE.md), and [TASK_LIFECYCLE.md](TASK_LIFECYCLE.md)):

- **Roadmap `2.8`–`2.10`:** Simulator CLI runner and 2D debug grid rendering.
- **Phase 3–4:** `RobotAgent`, local decision loops, occupancy perception updates, `GridGraph`, Dijkstra, A*, and dynamic rerouting.
- **Phase 5–7:** `MessageCodec`, `P2PTransport` (`aioquic` / simulated transport), network fault injection, `ReservationTable`, conflict negotiation, deadlock recovery, task auctions, `TaskOwnershipCertificate` voting/quorum, and leases.
- **Phase 8–14:** Edge ML models, FastAPI endpoints, MQTT telemetry, PostgreSQL/Redis persistence, Next.js dashboard, and benchmarks.
