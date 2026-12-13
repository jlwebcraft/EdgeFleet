# EdgeFleet — System Architecture

**Project:** EdgeFleet — Edge-AI Based Distributed Fleet Coordination for Autonomous Mobile Robots (AMRs) in Smart Warehouses
**Problem Statement:** SIH26123 · Smart Automation · Software (Smart India Hackathon 2026)
**Team:** ALPHACODERS_LJIET (Team ID: 165693)
**Status:** Architecture Specification (`ROADMAP.md` Item 1.6 — Planned System; application components are **not yet implemented**)
**Related Documents:** [ROADMAP.md](../ROADMAP.md) · [Product Specification](PRODUCT_SPEC.md) · [README.md](../README.md)

---

## 1. Architectural Principles

EdgeFleet is governed by ten non-negotiable architectural principles aligned with [ROADMAP.md](../ROADMAP.md) and [PRODUCT_SPEC.md](PRODUCT_SPEC.md):

1. **Decentralized Robot Decision-Making:** Each AMR agent computes its own routes, conflict negotiations, and task bids locally. Eliminating a central motion planner removes single points of failure and prevents server-roundtrip bottlenecks as fleet size increases.
2. **Peer-to-Peer Robot Coordination:** Robots share state, movement intents, reservations, and task claims directly with peers over a P2P communication layer rather than routing control commands through FastAPI, MQTT, PostgreSQL, or the dashboard.
3. **Local Path Planning:** Each robot agent invokes A* and Dijkstra locally against its own occupancy view, allowing immediate dynamic rerouting when aisles become obstructed or peer reservations block a path.
4. **Independent Safety Enforcement:** The Warehouse Simulation Engine enforces physical/grid safety invariants (cell exclusion, obstacle boundaries, no illegal edge swaps) independently of robot agents and AI predictions. Even if a peer message drops or an ML estimate errs, unsafe steps cannot be committed to world state.
5. **Deterministic Simulation:** Given identical maps, initial robot states, task workloads, fault schedules, and random seeds, simulation runs must produce identical execution traces and benchmark metrics.
6. **Separation of Simulation Time and Wall-Clock Time:** Simulation progression is driven by discrete simulation ticks/steps rather than wall-clock sleeps, ensuring reproducibility across hardware speeds and allowing faster-than-real-time multi-seed benchmarking.
7. **Fault-Tolerant Communication:** Peer communication assumes unreliability (latency, jitter, packet loss, duplication, reordering, and partitions). State payloads use versioning, sequence numbers, and TTL expiry so agents fall back to safe local holding when peer information expires.
8. **AI-Assisted Predictions Rather Than AI-Dependent Safety:** Optional edge ML models (ETA, congestion, battery, task duration) inform local heuristics and task bidding only. Safety rules never depend on ML output, and every model requires a deterministic non-ML fallback.
9. **Independent Observability Infrastructure:** Telemetry (MQTT), APIs (FastAPI), storage (PostgreSQL), optional caching (Redis), and the monitoring dashboard (Next.js) form an isolated observability plane. Failures in observability services must never halt or corrupt decentralized robot coordination.
10. **Modular and Testable Components:** Core simulation, agent decision loops, pathfinding, P2P transport, conflict resolution, task allocation, edge inference, and backend/frontend layers communicate through explicit typed interfaces so components can be unit-tested, mocked, and verified independently.

---

## 2. High-Level System Architecture

EdgeFleet separates world execution, decentralized robot intelligence, and external observability into ten logical components.

### A. Warehouse Simulation Engine

- **Responsibilities:**
  - Warehouse world representation (dimensions, traversable cells, pickup/drop-off stations, static obstacles).
  - Authoritative grid and environment state management.
  - Discrete simulation clock and deterministic tick scheduler.
  - Step-by-step robot state updates (committed pose updates, energy drain, task progression).
  - Dynamic obstacle and fault-event injection management.
  - Shared task environment lifecycle tracking (exposing newly created tasks and recording completed/failed task outcomes).
  - Collision and movement invariant enforcement (rejecting/flagging cell overlaps, obstacle penetrations, and illegal edge swaps).
  - Task-execution epoch-fencing verification (rejecting task-execution action proposals carrying an expired or superseded `ownership_epoch` per [ADR-014](decisions/ADR-014-fixed-membership-majority-quorum-ownership.md), without centrally selecting task owners).
  - Structured simulation event generation for logging and telemetry export.
- **Architectural Boundary — Simulation Execution Authority vs. Robot Decision Authority:**
  For developers implementing the simulation scheduler and agent loop, authority is strictly partitioned as follows:
  - **Simulation Execution Authority (Warehouse Simulation Engine owns):** simulated world geometry, simulation clock and execution scheduling, accepted world-state transitions, static obstacle state, collision invariant enforcement, and deterministic action application. The simulation engine may **accept, reject, or validate** proposed robot actions according to simulation safety invariants, and **must not** independently choose routes or make centralized fleet coordination decisions.
  - **Robot Decision Authority (Each Independent Robot Agent owns):** local path planning, movement intent generation, next-action selection, peer negotiation, local conflict handling, and task participation decisions.
  - World-state execution (the grid/physics arbiter) is therefore strictly isolated from decentralized robot intelligence (each agent's local decision loop).

### B. Individual Robot Agent

Every AMR in the simulation is represented by an independent logical agent instance maintaining isolated memory and state.

- **Responsibilities:**
  - **Local robot state:** Own pose, velocity/step state, battery level, health status, and lifecycle availability (`idle`, `assigned`, `navigating`, `blocked`, `charging`, `failed`, `offline`).
  - **Local decision cycle:** Sense/ingest peer & local updates → update beliefs → evaluate task/route/conflict state → emit P2P intents/negotiations → submit next action to simulation.
  - **Local map/occupancy information:** Agent-local view of static layout plus dynamically observed obstacles.
  - **Peer-state cache:** Bounded, versioned, TTL-tracked cache of known peer states and reservations.
  - **Movement intent:** Proposed next step/action, goal, and deterministic priority context.
  - **Local path planning:** Invoking the Path Planning Module for initial routes and dynamic rerouting.
  - **Conflict detection & peer negotiation:** Checking planned steps against peer trajectories/reservations and negotiating right-of-way.
  - **Reservation handling:** Creating, broadcasting, renewing, and expiring local time-window reservations.
  - **Task participation:** Evaluating announced tasks, publishing claims/bids, confirming ownership, and releasing tasks upon fault.
  - **Battery and health state:** Tracking energy reserves, triggering low-battery safe transitions, and emitting heartbeats.
  - **Fault handling:** Executing conservative safe holds during partitions, stale peer state, or blocked aisles.
- **Multi-Agent Operation:** Multiple agents execute inside the same warehouse simulation by stepping on the shared simulation clock while keeping internal state, perception views, planners, and P2P caches isolated per agent ID.

### C. Path Planning Module

- **Responsibilities:**
  - Grid graph abstraction and deterministic neighbor generation.
  - Optimal **Dijkstra** shortest-path search.
  - Heuristic-guided **A\*** search using an admissible heuristic aligned with the grid movement model.
  - Route validation (verifying path continuity, obstacle clearance, and bounds).
  - Static and known dynamic obstacle avoidance.
  - Local dynamic replanning when a planned cell becomes obstructed or reserved by a higher-priority peer.
- **Invocation Constraint:** Path planning is a pure local library/module invoked independently by each robot agent against its own local occupancy view—never by a central server on behalf of the fleet.

### D. P2P Communication Layer

- **Responsibilities:**
  - Robot peer discovery and identity verification metadata.
  - Direct exchange of robot state, movement intent, task status, negotiation proposals, reservation announcements, and acknowledgements.
  - State freshness enforcement using simulation ticks/timestamps, sequence/version numbers, and message TTL/expiry.
  - Duplicate and out-of-order message filtering.
  - Network failure handling (timeouts, bounded retries/backoff, heartbeat monitoring, and partition/reconnect handling).
  - Simulated network-fault injection adapter (latency, jitter, packet loss, duplication, reordering, temporary partitions).
- **Transport Abstraction:** Agent logic communicates solely through an abstract `P2PTransport` interface (`send`, `broadcast`, `receive`, `discover_peers`), decoupling coordination algorithms from the underlying wire protocol. Per [ADR-006](decisions/ADR-006-p2p-transport.md), **QUIC** (`aioquic`) is selected as the networked MVP transport behind this abstraction while simulation runs use an in-process simulated transport; concrete transport implementation remains pending Phase `5.3`–`5.5`.

### E. Conflict Resolution

- **Responsibilities:**
  - Predictive conflict detection over planned routes and time windows (same-cell conflicts, crossing paths, edge swaps).
  - Decentralized time-window reservation management with explicit TTL expiry.
  - Deterministic right-of-way negotiation and tie-breaking so independent peers converge on identical yield/proceed outcomes without central arbitration.
  - Decentralized deadlock detection (identifying wait-for cycles or gridlock) and bounded recovery (priority-based backoff, yielding, and local rerouting).
- **Decentralization Constraint:** All conflict detection and negotiation execute peer-to-peer between involved robot agents. There is no centralized conflict-resolution server.

### F. Distributed Task Allocation

- **Responsibilities:**
  - Observing shared task availability announcements.
  - Local suitability evaluation (robot availability, battery/health, distance/ETA, current workload, task priority).
  - Peer-coordinated task claiming/bidding and deterministic duplicate-claim prevention.
  - Explicit ownership confirmation and lifecycle tracking.
  - Automated reassignment when an owner fails, times out, or loses route reachability.
- **Allocated Protocol:** Task allocation remains strictly decentralized. Per [ADR-014](decisions/ADR-014-fixed-membership-majority-quorum-ownership.md) (superseding [ADR-013](decisions/ADR-013-exclusive-task-ownership-and-lease-protocol.md), [ADR-012](decisions/ADR-012-task-ownership-lifecycle-and-partition-policy.md), and [ADR-008](decisions/ADR-008-decentralized-task-allocation.md)), EdgeFleet adopts a **Static Fixed-Membership Majority Quorum (`Q = floor(N / 2) + 1`) + Lease-Protected Epoch Bid-and-Claim** protocol with durable single-vote records, explicit `TaskOwnershipCertificate` evidence, no unilateral removal of unreachable robots, and no dynamic membership reconfiguration in the MVP; code implementation remains pending Phase `7.2`–`7.7`.

### G. Edge AI

- **Responsibilities (Optional Local Intelligence):**
  - Local **ETA prediction** along candidate routes.
  - Local **congestion prediction** for aisles and intersections.
  - Local **battery/energy prediction** for task feasibility checks.
  - Local **task-duration prediction** to refine task suitability scoring.
- **Safety & Baseline Guardrails:** Predictions run locally per agent (using `scikit-learn` / `XGBoost` when proven beneficial over non-ML baselines). Deterministic safety checks and collision avoidance never depend on ML predictions, and agents automatically fall back to deterministic heuristics if models are unavailable or fail validation.

### H. Backend API

- **Technology:** FastAPI (Python).
- **Responsibilities:**
  - Operator-facing REST/monitoring endpoints and API versioning.
  - Scenario configuration and simulation run management (start/stop/select runs).
  - Operator task submission (introducing new tasks into the shared simulation environment).
  - Historical run, event, alert, and benchmark metric query endpoints.
  - Health checks and observability integration with persistence/telemetry stores.
- **Submission vs. Allocation Distinction:** FastAPI may inject operator-submitted tasks into the shared warehouse task pool, **but it must never centrally assign or select which robot executes a task**, nor compute or override robot routes.

### I. Telemetry and Observability

- **Technology Direction:** MQTT (transport), PostgreSQL (persistence), Redis (optional transient cache only where justified).
- **Responsibilities:**
  - Publishing robot snapshots, simulation events, conflicts, deadlocks, task transitions, and network fault events for monitoring.
  - Consuming and persisting run histories, metrics, and model-evaluation metadata in PostgreSQL.
  - Supporting real-time and post-run diagnostics and analytics.
- **Strict Separation Rationale:**
  - **Why MQTT is NOT the robot coordination control plane:** MQTT uses a brokered pub/sub topology that introduces a central broker dependency and is scoped strictly to one-way observability telemetry. Robot coordination must operate over direct P2P links so broker loss does not halt robot movement or negotiation.
  - **Why PostgreSQL is NOT the authoritative real-time movement state:** Database writes are asynchronous observability records, too slow and centralized for tick-level motion control. Authoritative real-time state lives in the Simulation Engine (world truth) and individual Robot Agents (local decision state).
  - **Why Redis remains optional:** Redis will only be introduced if concrete live-state caching or dashboard fan-out benchmarks justify its operational complexity in Phase 10.

### J. Fleet Dashboard

- **Technology:** Next.js, TypeScript, Tailwind CSS.
- **Responsibilities:**
  - Live and replayed 2D warehouse grid visualization.
  - Displaying robot positions, planned routes, active intents/reservations, conflict indicators, battery/health, task status, and peer/network connectivity status.
  - Displaying run KPIs, Stop-and-Wait vs. EdgeFleet benchmark comparisons, and searchable system alerts/event timelines.
- **Observability & Management Boundary:** The dashboard provides both read-oriented fleet observability and coarse operator management controls (scenario configuration, simulation start/stop, and unallocated task submission). It must never become a centralized movement decision-maker or send step-by-step steering commands to robots.

---

## 3. Decentralized vs. Observability Architecture

EdgeFleet explicitly separates **three distinct system concerns** so that operator management and monitoring never collapse into centralized robot control:

### 3.1 Three Distinct System Concerns

1. **Operator Management Plane**
   - **Responsibilities:** Warehouse scenario configuration, simulation configuration, unallocated task submission, simulation start/stop controls, and access to historical results.
   - **Components:** Next.js dashboard, FastAPI backend, and the simulation environment/task ingress interface.
   - **Boundary:** Operator management operations are explicitly permitted (these endpoints are not strictly read-only). FastAPI may introduce tasks into the shared task environment, **but it must NOT** select which robot executes a task, calculate robot movement commands, perform centralized path planning, resolve peer conflicts, or override decentralized robot decisions during normal operation.
2. **Decentralized Robot Coordination Plane (Plane A)**
   - **Responsibilities:** Local robot state, local path planning, peer-to-peer communication, task claiming, conflict negotiation, reservations, and deadlock detection and recovery.
   - **Independence:** Ordinary robot-to-robot coordination must **not** require FastAPI, MQTT, PostgreSQL, Redis, or the dashboard.
3. **Observability Plane (Plane B)**
   - **Responsibilities:** Telemetry collection, event publishing, MQTT transport, historical persistence, monitoring, performance analytics, and dashboard visualization.
   - **Boundary:** The telemetry pipeline flows outward from simulation/agents toward storage and visualization and remains strictly separate from robot coordination.

### Plane A — Decentralized Coordination

```text
Robot Agent 1 <----> Robot Agent 2
       ^                    ^
       |                    |
       v                    v
Robot Agent 3 <----> Robot Agent 4
```

Inside Plane A, each robot agent independently:
- Maintains isolated local state, occupancy map, and peer cache.
- Plans collision-free paths locally using A* or Dijkstra.
- Shares state, intents, and time-window reservations directly with peers over the P2P layer.
- Negotiates right-of-way conflicts and recovers from wait-for deadlocks without central arbitration.
- Evaluates, claims, and reassigns tasks cooperatively with peers.
- Submits proposed movement actions to the Simulation Engine (which holds Simulation Execution Authority to validate invariants and commit accepted world-state transitions, not Robot Decision Authority).

Plane A requires **zero central coordinator** for navigation, conflict resolution, or task allocation.

### Plane B — Observability

```text
Robot Agents / Simulation
          |
          v
      Telemetry
          |
          v
         MQTT
          |
          v
   Monitoring Backend
          |
          v
      PostgreSQL
          |
          v
     Fleet Dashboard
```

Inside Plane B, agents and the simulation engine emit read-only telemetry snapshots and lifecycle events through a non-blocking telemetry publisher to an MQTT broker (or run-log exporter). The monitoring backend consumes telemetry, persists historical records in PostgreSQL (and optionally caches transient views in Redis if justified), and serves read-oriented APIs to the Next.js Fleet Dashboard.

### Plane Independence

- **Plane A operates autonomously without Plane B or Operator Management availability:** If the Next.js dashboard disconnects, FastAPI restarts, PostgreSQL becomes unreachable, or the MQTT broker drops offline, active simulation stepping and P2P robot coordination continue unaffected (though new operator management submissions are unavailable while FastAPI/Dashboard are down).
- **Operator Management & Plane B never control Plane A motion:** Telemetry flows outward toward observability; Operator Management interacts solely via coarse simulation lifecycle controls and unallocated task submission into the shared environment.

---

## 4. Component Interactions

All interface contracts remain decoupled behind abstract transport ([ADR-006](decisions/ADR-006-p2p-transport.md)) and codec ([ADR-007](decisions/ADR-007-message-serialization.md)) interfaces; concrete message schemas remain pending Phase `5.1`.

| # | Sender | Receiver | Purpose | Data Exchanged | Direction | Failure Behaviour |
|---|--------|----------|---------|----------------|-----------|-------------------|
| 1 | Robot Agent ↔ Simulation Engine | Mutual | Deliver local perceptions/world ticks and submit proposed robot actions | Local grid observations, active task pool, tick clock; proposed step/action, fault/battery updates | Bidirectional | Invalid/colliding actions rejected by Simulator and logged as safety violations; missing agent action treated as idle/halt |
| 2 | Robot Agent ↔ Path Planning Module | Mutual | Compute and validate local shortest paths and dynamic reroutes | Local occupancy grid, start/goal coordinates, blocked cells; ordered waypoint list, route cost, no-path status | Bidirectional (local call) | Unreachable goal returns explicit no-path; agent halts safely and flags task/reassignment |
| 3 | Robot Agent ↔ P2P Adapter | Mutual | Send and receive direct peer messages abstracting network transport | Outbound/inbound P2P envelopes (state, intent, reservation, negotiation, task claim, heartbeat, ACK) | Bidirectional | Dropped/timed-out sends trigger bounded retries; unreachable peer triggers stale marking and safe local holding |
| 4 | Robot Agent ↔ Local Prediction Modules | Mutual | Obtain optional local ETA, congestion, battery, or task-duration estimates | Local features (route, traffic counts, battery, task attributes); scalar estimates + confidence | Bidirectional (local call) | Missing model, invalid input, or exception triggers immediate fallback to deterministic non-ML baseline |
| 5 | Robot Agent ↔ Peer Robot Agents (via P2P) | Mutual | Coordinate decentralized movement, reservations, deadlocks, and task ownership | Versioned pose, intent, route, reservations, right-of-way proposals, task bids/claims, heartbeats | Bidirectional (P2P mesh) | Stale/duplicate/malformed payloads discarded; expired peer reservations cleared safely; partition triggers conservative stop |
| 6 | FastAPI Backend ↔ Simulation Engine | Mutual | Manage simulation runs, scenario parameters, and inject operator tasks | Run start/stop commands, map/seed config, unallocated task definitions; run lifecycle status & summary | Bidirectional | Backend downtime does not interrupt active simulation; invalid scenario config rejected before run start |
| 7 | Simulation Engine / Robot Agents → Telemetry Publisher (MQTT) | Telemetry Consumer / Backend | Stream non-blocking observability snapshots and lifecycle events | Tick snapshots, robot poses, routes, conflicts, deadlocks, task events, network fault counts | Unidirectional (outward) | MQTT broker outage causes telemetry buffering/drop without blocking Plane A coordination |
| 8 | FastAPI Backend ↔ PostgreSQL (and Optional Redis) | Mutual | Persist and query historical runs, events, benchmarks, and model metadata | Scenarios, run records, snapshots, events, metrics, evaluation reports | Bidirectional | DB outage degrades historical/dashboard reads with explicit API error status; live simulation remains unaffected |
| 9 | FastAPI Backend ↔ Next.js Fleet Dashboard | Mutual | Render fleet map/KPIs and accept operator scenario/task requests | Map state, routes, reservations, alerts, metrics, baseline comparisons; scenario/task creation payloads | Bidirectional (UI ↔ API) | API/network errors display explicit UI error/disconnected states without impacting simulation execution |

---

## 5. Trust Boundaries

EdgeFleet defines six trust boundaries to isolate authority, validate untrusted inputs, and prevent malformed or stale data from causing unsafe behaviour. Cryptographic signing/auth implementation details are deferred to dedicated security design in later phases (`10.x` / `14.1`–`14.2`).

### 1. Operator / Browser ↔ FastAPI Boundary
- **Crossing Data:** Scenario configurations, run control commands, unallocated task submissions, and read/filter query parameters.
- **Components Involved:** Browser (Next.js UI or API client) ↔ FastAPI Backend.
- **Validation Requirements:** Strict schema validation (types, coordinate bounds, valid priorities), query sanitization, and input size limits.
- **AuthN/AuthZ Concerns:** Management/write endpoints exposed beyond `localhost` must enforce authentication and role/access controls (Roadmap `14.2`); read-only vs. control operations must be separated.
- **Stale/Malformed & Replay Risks:** Malformed JSON, duplicate task submissions, or stale UI run actions; mitigated via strict schema validation, idempotency/run-state checks, and rejecting control actions on terminated runs.
- **Failure Behaviour:** Return explicit HTTP `4xx`/`5xx` error responses without crashing FastAPI or altering running simulation state.

### 2. FastAPI ↔ Persistence Boundary (PostgreSQL / Optional Redis)
- **Crossing Data:** SQL queries, scenario/run records, telemetry events, and benchmark metrics.
- **Components Involved:** FastAPI / Telemetry Ingestion Service ↔ PostgreSQL (and optional Redis).
- **Validation Requirements:** Parameterized queries / ORM bindings (preventing SQL injection), schema constraints, and migration versioning.
- **AuthN/AuthZ Concerns:** Least-privilege database credentials supplied via runtime environment configuration, never committed to Git.
- **Stale/Malformed & Replay Risks:** Out-of-order telemetry writes or duplicate event persistence; mitigated using run IDs, tick/sequence keys, and unique constraints.
- **Failure Behaviour:** Connection failures surface degraded persistence/API errors while keeping simulation coordination operational.

### 3. Robot-to-Robot Network Boundary
- **Crossing Data:** Peer state, movement intents, route segments, time-window reservations, negotiation messages, task claims, and heartbeats.
- **Components Involved:** Robot Agent P2P Adapter ↔ Simulated/Physical Network ↔ Peer Robot Agent P2P Adapter.
- **Validation Requirements:** Strict schema validation on all incoming messages (sender ID, schema version, coordinate validity, positive TTL, non-negative sequence).
- **AuthN/AuthZ Concerns:** Peer identity consistency (verifying declared sender matches peer session/channel identity; future transport-level peer authentication deferred to transport/security design).
- **Stale/Malformed & Replay Risks:** High risk due to simulated packet loss, reordering, duplication, and partitions. Mitigated via monotonic sequence/version checks, simulation-tick freshness checks, TTL expiry, and deduplication caches.
- **Failure Behaviour:** Reject malformed/stale/duplicate messages; on timeout/partition, mark peer unreachable, clear expired reservations, and hold safely before unverified shared zones.

### 4. Individual Agent Isolation Boundary
- **Crossing Data:** Only explicit inputs from local perception, P2P adapter, local planner, and optional local predictor may enter an agent's state; agents must not mutate another agent's internal memory directly.
- **Components Involved:** Each Robot Agent instance ↔ all external modules and sibling agents.
- **Validation Requirements:** No shared mutable state references across agents; immutable/copied snapshots across boundaries.
- **AuthN/AuthZ Concerns:** Logical isolation ensures a crashed or compromised agent cannot corrupt peer caches or simulation truth.
- **Stale/Malformed & Replay Risks:** Stale internal beliefs after local replanning or missed ticks; mitigated by versioning local snapshots and clearing obsolete local reservations upon replan.
- **Failure Behaviour:** An agent exception transitions that agent to `failed`/`offline` safely without crashing sibling agents or the Simulation Engine.

### 5. Agent / Simulation → Telemetry Boundary
- **Crossing Data:** Read-only telemetry snapshots, conflict/deadlock alerts, task lifecycle events, and metrics.
- **Components Involved:** Simulation Engine / Robot Agents → Telemetry Publisher → MQTT Broker → Monitoring Backend.
- **Validation Requirements:** Well-formed telemetry payload schemas with run ID, timestamp/tick, and source ID; consumer-side validation before persistence.
- **AuthN/AuthZ Concerns:** Telemetry consumers must not be granted write/control channels back into Plane A robot movement; MQTT broker credentials managed safely via environment config.
- **Stale/Malformed & Replay Risks:** Delayed, duplicate, or out-of-order MQTT messages; mitigated via event IDs, simulation ticks, and idempotent ingestion.
- **Failure Behaviour:** Broker disconnection or slow consumers drop or buffer telemetry without blocking agent decision loops or simulation ticks.

### 6. Simulation Environment Boundary
- **Crossing Data:** Proposed robot step actions / task completions entering the Simulation Engine; validated world observations and tick events leaving it.
- **Components Involved:** Robot Agents & Scenario/Fault Injectors ↔ Warehouse Simulation Engine.
- **Validation Requirements:** The Simulation Engine independently verifies every proposed move against map bounds, static/dynamic obstacles, current robot positions, and edge-swap invariants—regardless of what agents negotiated or predicted—and rejects task-execution proposals carrying an expired or superseded `ownership_epoch` ([ADR-014](decisions/ADR-014-fixed-membership-majority-quorum-ownership.md) Section 14).
- **AuthN/AuthZ Concerns:** Only the Simulation Engine mutates authoritative world occupancy and records official collision/metric counts.
- **Stale/Malformed & Replay Risks:** Stale action proposals from lagged agents or expired task-ownership epochs; rejected via current-tick matching and epoch-fencing verification.
- **Failure Behaviour:** Illegal or colliding step proposals are blocked/flagged by the Simulation Engine, preventing unsafe world-state transitions and recording violation metrics accurately.

---

## 6. Data Ownership and State Management

### 6.1 Data Ownership Matrix

| Data Domain | Authoritative Owner | State Classification | Replicated / Exposed To | Freshness / Lifecycle Rules |
|-------------|---------------------|----------------------|-------------------------|-----------------------------|
| **Warehouse configuration** | Simulation Engine (loaded from scenario config) | Authoritative static config | Robot Agents (initial map), FastAPI, PostgreSQL | Immutable per run (dynamic obstructions tracked separately) |
| **World occupancy** | Simulation Engine | Authoritative world state | Partial local perception to Robot Agents; snapshots to Telemetry | Updated deterministically each simulation tick |
| **Robot local state** | Individual Robot Agent | Authoritative local state | Summarized via P2P to Peers & via Telemetry to Observability | Incremented version/tick on every state change |
| **Shared peer state** | Originating Robot Agent (cached locally by each Peer) | Replicated / shared state | Receiving Robot Agents (read-only peer cache) | Subject to sequence ordering, tick staleness checks, and TTL expiry |
| **Planned paths** | Individual Robot Agent | Authoritative local state | Shared selectively with Peers (conflict checks) & Telemetry | Invalidated and recomputed upon local replan or blocked cell |
| **Movement intent** | Individual Robot Agent | Authoritative local state (shared via P2P) | Peer Robot Agents & Telemetry | Valid only for declared tick/horizon; expires automatically |
| **Reservations** | Requesting / Holding Robot Agent (negotiated with Peers) | Replicated / shared coordination state | Peer Robot Agents & Telemetry | Must carry explicit TTL/expiry; auto-cleared on timeout or replan |
| **Tasks (definitions & pool)** | Simulation Task Environment (seeded by Scenario/Backend) | Authoritative task catalog | Visible to all healthy Robot Agents & Backend/Dashboard | Transitions strictly along valid task lifecycle states |
| **Task ownership** | Claiming Robot Agent (consensus via P2P protocol) | Replicated / shared coordination state | Peer Robot Agents, Simulation tracking, Telemetry | Deterministic tie-breaking prevents dual ownership; cleared on failure/timeout |
| **Battery information** | Simulation Engine (physical drain truth) / Agent (local belief) | Authoritative local/sim state | Peers (via P2P health) & Telemetry | Updated per tick; low-battery threshold triggers safe transitions |
| **Edge AI predictions** | Individual Robot Agent (local predictor) | Derived predictions | Local Agent heuristics only (optional diagnostic telemetry) | Ephemeral; discarded on invalid inputs/errors in favor of non-ML baseline |
| **Telemetry** | Monitoring Backend / MQTT stream | Historical observability data | PostgreSQL & Fleet Dashboard | Append-only event/snapshot stream tagged with run ID & simulation tick |
| **Historical metrics** | Benchmark Runner / Monitoring Backend | Historical observability data | PostgreSQL, JSON/CSV exports, Fleet Dashboard | Computed from verified simulation run traces after/during execution |

### 6.2 Stale Information, Versioning, and Expiry Rules

Because P2P delivery is non-instantaneous and unreliable under fault injection, peer caches are **never assumed globally consistent**:

- **Versions & Sequence Numbers:** Every agent tags state snapshots and P2P messages with monotonically increasing sequence/version counters so receivers drop replayed or out-of-order packets.
- **Simulation-Tick Timestamps:** Payloads carry the originating simulation tick so peers evaluate age deterministically without relying on wall-clock synchronization.
- **Explicit TTL / Expiry:** Shared peer states, movement intents, and time-window reservations carry bounded validity lifetimes. Once expired, peers stop treating them as active guarantees and transition affected coordination decisions to safe fallback checks.
- *Related ADRs & Pending Implementation:* Dual vertex and canonical undirected-edge reservation semantics (`(cell, tick)` + `(min(A, B), max(A, B), tick)`) are specified in [ADR-011](decisions/ADR-011-vertex-and-edge-reservation-semantics.md) (superseding [ADR-005](decisions/ADR-005-reservation-strategy.md)), and serialization/envelope metadata requirements (UTF-8 JSON behind `MessageCodec`) are specified in [ADR-007](decisions/ADR-007-message-serialization.md); concrete Python wire schemas remain pending Phase `5.1` and `6.3`.

---

## 7. End-to-End Data Flows

### Flow 1: Warehouse Initialization
- **Trigger:** Operator (via FastAPI/Dashboard) or Benchmark Runner initiates a scenario with map, seed, and parameters.
- **Participating Components:** FastAPI/Benchmark Runner, Simulation Engine, Scenario/Map Loader, Telemetry Publisher.
- **Sequence:** (1) Scenario configuration and map geometry are validated (bounds, obstacles, stations, spawn cells). (2) Simulation Engine initializes the deterministic RNG from the fixed seed, resets tick counter to `0`, and builds world occupancy. (3) Initial run metadata is emitted to Telemetry/PostgreSQL if observability is active.
- **Expected Result:** A deterministic warehouse world is ready for agent registration.

### Flow 2: Robot Initialization and Agent Registration
- **Trigger:** Warehouse initialization completes and configured fleet size ($N$ robots) is spawned.
- **Participating Components:** Simulation Engine, Robot Agents ($1..N$), P2P Discovery/Adapter.
- **Sequence:** (1) Simulation places robots on valid spawn cells with initial battery/health. (2) Each Robot Agent initializes isolated local state, local occupancy map, and local planner. (3) Agents register with the P2P layer and discover active peer identities. (4) Initial agent availability (`idle`) is broadcast via P2P and optionally emitted to Telemetry.
- **Expected Result:** All $N$ independent agents are active and peer-aware without any central planner assigning initial routes.

### Flow 3: Peer-State Exchange
- **Trigger:** Simulation tick advances, an agent changes state/intent, or heartbeat interval elapses.
- **Participating Components:** Sending Robot Agent, P2P Adapter (and simulated network layer), Receiving Peer Robot Agents.
- **Sequence:** (1) Sender packages current position, intent, task status, route/reservations, battery/health, sequence number, tick, and TTL. (2) P2P layer delivers message (subject to simulated latency/loss/reordering). (3) Receivers validate schema, sequence monotonicity, and TTL; valid updates refresh their local peer-state cache while stale/duplicate messages are discarded.
- **Expected Result:** Peers maintain bounded, freshness-verified situational awareness of neighboring robots.

### Flow 4: Decentralized Task Allocation
- **Trigger:** Scenario generator or operator (via FastAPI) injects a new pickup-and-delivery task into the shared task environment.
- **Participating Components:** Task Environment (or FastAPI task endpoint), Healthy Robot Agents, P2P Communication Layer, Distributed Task Allocation logic.
- **Sequence:** (1) New task (`created`) becomes visible in the shared environment without any central assignment. (2) Eligible agents evaluate suitability locally (availability, battery, distance/ETA, workload, priority, optional edge predictions). (3) Candidate agents exchange task claims/bids via P2P. (4) Deterministic tie-breaking resolves simultaneous claims; the winning agent confirms acceptance (`assigned`/`accepted`), notifies peers, and begins execution.
- **Expected Result:** Exactly one healthy robot owns the task; no central allocator selects the winner.

### Flow 5: Local Path Planning and Movement
- **Trigger:** An agent holds an accepted task (to pickup, then drop-off) or must relocate.
- **Participating Components:** Robot Agent, Path Planning Module (A* / Dijkstra), Conflict Detector, P2P Adapter, Simulation Engine.
- **Sequence:** (1) Agent invokes local A* or Dijkstra on its local occupancy grid. (2) Agent checks the planned route against cached peer reservations and publishes updated intent/reservations via P2P. (3) If next step has no valid conflicting reservation, agent submits the step action to the Simulation Engine. (4) Simulation Engine validates safety invariants, advances robot pose and battery, and increments world tick.
- **Expected Result:** Robot advances deterministically along a collision-free route toward its task station.

### Flow 6: Conflict Detection and Negotiation
- **Trigger:** Two or more agents detect overlapping cells, crossing trajectories, or edge swaps within their lookahead reservation horizon.
- **Participating Components:** Conflicting Robot Agents, Predictive Conflict Detector, Reservation Table, P2P Negotiation Protocol.
- **Sequence:** (1) Agents identify conflict from peer route/reservation updates. (2) Agents exchange negotiation messages and apply deterministic right-of-way/priority tie-breaking rules. (3) Higher-priority agent retains/confirms its reservation; yielding agent holds in a safe cell or triggers local rerouting. (4) If a wait-for cycle is detected, deadlock recovery triggers priority-based backoff and replanning.
- **Expected Result:** Contested cells are traversed sequentially with zero collisions and deadlock resolution.

### Flow 7: Blocked Aisle and Dynamic Rerouting
- **Trigger:** A dynamic obstacle or stalled robot blocks a cell on an agent's planned path.
- **Participating Components:** Affected Robot Agent, Local Perception, Path Planning Module, P2P Adapter, Simulation Engine.
- **Sequence:** (1) Agent observes the blocked cell via local perception (or peer fault broadcast) and updates its local occupancy grid. (2) Agent cancels obsolete future reservations and invokes local path planner to compute a detour. (3) Revised route and reservations are broadcast via P2P. (4) If no path exists, agent transitions to `blocked`/safe hold and triggers task timeout/reassignment policy if unresolved.
- **Expected Result:** Agent safely avoids the obstruction via detour or halts safely without collision.

### Flow 8: Robot Failure and Task Reassignment
- **Trigger:** An active robot suffers a simulated crash, hardware fault, or critical battery depletion while holding an incomplete task.
- **Participating Components:** Failed Robot Agent, Peer Robot Agents, Heartbeat/Health Monitor, Simulation Engine, Task Allocation protocol.
- **Sequence:** (1) Failed agent stops advancing (and broadcasts failure status if able) while Simulation marks its unit health failed/offline. (2) Peers detect missing heartbeats/failure status and expire the failed agent's reservations safely. (3) Incomplete task is released back to reassignable state. (4) Healthy peers run decentralized allocation (Flow 4) to claim and complete the remaining task, while routing around the stalled robot's cell.
- **Expected Result:** Fleet isolates the failed unit safely and recovers task execution without central intervention.

### Flow 9: Network Interruption and Recovery
- **Trigger:** Simulated network fault injects severe packet loss, high latency, or a temporary partition isolating robot subsets.
- **Participating Components:** Partitioned Robot Agents, Peer Agents, Simulated Network Layer, P2P Timeout/Heartbeat Manager.
- **Sequence:** (1) Heartbeats time out; agents mark unreachable peers' cached states as stale/expired. (2) Isolated agents restrict movement to locally verified safe cells and refrain from entering unconfirmed contested zones blindly. (3) When network connectivity restores, agents exchange current sequence-numbered snapshots, discard older buffered duplicates, clear stale claims, and resume cooperative planning.
- **Expected Result:** Zero collisions during the partition and seamless resumption of peer coordination upon reconnect.

### Flow 10: Telemetry and Dashboard Updates
- **Trigger:** Simulation tick completes or significant coordination/fault event occurs.
- **Participating Components:** Simulation Engine / Robot Agents, Telemetry Publisher, MQTT Broker, Monitoring Backend, PostgreSQL (optional Redis), Next.js Fleet Dashboard.
- **Sequence:** (1) Simulation/agents emit asynchronous telemetry events/snapshots to MQTT. (2) Monitoring Backend ingests messages, stores run records/events in PostgreSQL (and updates optional cache if used). (3) Next.js Dashboard fetches or subscribes to read APIs from FastAPI to update map positions, routes, reservations, alerts, and KPIs.
- **Expected Result:** Operators observe live/replayed fleet state accurately with zero coupling back to robot movement control.

### Flow 11: Benchmark Execution and Metric Collection
- **Trigger:** Developer or Fleet Manager launches a comparative benchmark suite (Stop-and-Wait vs. EdgeFleet).
- **Participating Components:** Benchmark Runner, Simulation Engine (Stop-and-Wait mode and EdgeFleet mode), Metric Collector, PostgreSQL / File Exporter, Fleet Dashboard.
- **Sequence:** (1) Benchmark Runner configures identical map, robot count, tasks, fault schedule, and seed list for both modes. (2) Both configurations run deterministically to completion/horizon. (3) Metric Collector aggregates collision count, deadlock count, completion time, wait time, throughput, utilization, distance, battery, replans, reassignments, and network events, computing the completion-time reduction percentage. (4) Results are exported in machine-readable format and surfaced in the Dashboard / evaluation reports.
- **Expected Result:** Repeatable, comparable evidence validating (or honestly refuting) SIH evaluation targets.

---

## 8. Failure and Recovery Architecture

| Failure Scenario | Affected Components | Components Remaining Operational | Recovery & Safety Behaviour |
|------------------|---------------------|----------------------------------|-----------------------------|
| **Single robot loses P2P connectivity** | P2P links to/from the isolated robot | Remaining robot agents, Simulation Engine, Plane B observability | Remaining agents continue operating using their own valid local state and safe fallback behaviour; the isolated robot holds before unconfirmed shared zones until reconnect |
| **P2P communication loss / partition** | P2P links between partitioned subsets | Simulation Engine, local agent perception/planning, Plane B observability | Agents detect heartbeat timeouts, mark peer state stale, halt before unconfirmed shared zones, and reconcile via sequence numbers on reconnect |
| **Stale peer state** | Receiving agent's peer cache | Originating agent, Simulation Engine, all non-stale interactions | Sequence/tick/TTL validation rejects outdated payloads; expired reservations auto-clear so shared cells do not remain permanently locked |
| **Robot failure (crash / battery depletion)** | Failed robot unit and its active task | All healthy peer agents, P2P mesh, Simulation Engine, Plane B | Peers detect failure/timeout, expire reservations, reassign incomplete task to healthy peer, and treat stalled robot cell as an obstacle |
| **Agent software failure / exception** | Faulting agent instance | Sibling agents, Simulation Engine, Plane B observability | Agent isolation prevents crash propagation; Simulation marks unit offline/failed and alerts Observability |
| **Simulation engine failure** | Simulation runtime & tick execution (no further ticks can advance) | Backend API, historical PostgreSQL data, Dashboard UI (showing error/stopped state) | **Simulation stops executing ticks; robot agents cannot advance in a failed simulation runtime.** Failure is logged/surfaced via API/UI for operator restart |
| **MQTT unavailable / disconnected** | Telemetry stream to Monitoring Backend | **All Plane A coordination & simulation components** | Existing decentralized robot coordination continues unaffected; telemetry publisher buffers or drops monitoring metrics without blocking ticks |
| **PostgreSQL unavailable** | Historical persistence, run/metric queries | **All Plane A coordination & simulation components**, MQTT broker | Existing coordination continues without historical persistence; backend returns explicit persistence errors for historical queries |
| **Fleet Dashboard unavailable** | Operator UI visualization & browser controls | **All Plane A coordination & simulation components**, FastAPI, MQTT, PostgreSQL | Robot agents continue coordinating normally; operators can reconnect once UI recovers |
| **FastAPI unavailable** | New operator submissions, management requests, and API reads | **All active Plane A coordination, existing tasks, & simulation**, MQTT broker | Existing tasks and ongoing robot coordination continue uninterrupted, while new operator submissions and management requests are unavailable until FastAPI recovers |
| **Dynamic warehouse obstacles** | Local aisle traversability along active routes | Simulation Engine, all agents, P2P mesh | Local perception detects blocked cells; agents cancel obsolete reservations, replan via local A*/Dijkstra, or halt safely if no route exists |
| **Conflicting task ownership** | Contending agents' task claim state | Simulation Engine, unrelated agents, Plane B | Deterministic tie-breaking selects one owner; duplicate claims are rejected/yielded and reconciled on confirmation |
| **Multi-robot deadlock** | Contending agents in wait-for cycle | Uninvolved agents, Simulation Engine, Plane B | Decentralized cycle detection triggers bounded priority backoff, yielding, and alternate-path replanning |

---

## 9. Logical Deployment Architecture

In the initial software-only prototype, EdgeFleet separates **Simulation & Coordination Runtime** from **Observability & Dashboard Services**:

- **Simulation & Coordination Runtime (Python):** Hosts the Simulation Engine, logical Robot Agent instances, Path Planning Module, P2P Communication Layer (with simulated network fault injection), Conflict Resolution, Task Allocation, and optional local Edge AI inference.
- **Observability & Backend Services:**
  - **MQTT Broker:** Receives non-blocking telemetry publications from the simulation/agents.
  - **FastAPI Backend:** Provides scenario/run configuration, task submission, telemetry ingestion (or separate worker), and read-oriented monitoring APIs.
  - **PostgreSQL:** Persists scenarios, runs, events, robot snapshots, and benchmark metrics.
  - **Redis (Optional):** Included only if a concrete live-state caching or pub/sub fan-out bottleneck justifies it in Phase 10.
- **Fleet Dashboard (Next.js / TypeScript / Tailwind CSS):** Runs as a web client communicating exclusively with FastAPI (never directly controlling Plane A robot motion).

**MVP Process Topology ([ADR-009](decisions/ADR-009-simulation-process-topology.md)):** Logical robot agents execute inside a single deterministic Python process with strict private state isolation and P2P interaction exclusively through `P2PTransport`, preserving a clean migration path to multi-process / networked QUIC agents ([ADR-006](decisions/ADR-006-p2p-transport.md)). Docker and Docker Compose packaging remain deferred to Phase `13`.

---

## 10. Technology Mapping

Preserves the exact technology direction defined in [ROADMAP.md](../ROADMAP.md) without introducing unrelated technologies:

| Component | Proposed Technology | Architectural Responsibility |
|-----------|---------------------|------------------------------|
| **Warehouse Simulation Engine** | Python | Deterministic 2D grid world execution, tick clock, invariant enforcement, fault injection |
| **Robot Agents & Coordination Logic** | Python | Isolated agent state, local decision cycle, conflict negotiation, deadlock recovery, task claiming |
| **Path Planning Module** | A* and Dijkstra (Python) | Occupancy-grid shortest-path search, heuristic navigation, obstacle avoidance, local replanning |
| **Edge Intelligence (Optional)** | `scikit-learn`, `XGBoost` (Python) | Local ETA, congestion, battery, and duration predictions with non-ML baselines and fallbacks |
| **Robot-to-Robot Coordination** | Direct P2P messaging | Transport-abstracted peer exchange of state, intent, reservations, negotiations, and task claims |
| **Telemetry Transport** | MQTT | Non-blocking, one-way observability event and snapshot transport (not coordination control) |
| **Backend API** | FastAPI (Python) | Scenario/run configuration, task submission into shared pool, read-oriented monitoring APIs |
| **Persistent Storage** | PostgreSQL | Durable storage for scenarios, runs, snapshots/events, tasks, metrics, and model metadata |
| **Transient Cache / Live State** | Redis (Optional) | Included only where a concrete caching/live-state use case justifies its addition |
| **Fleet Monitoring Dashboard** | Next.js, TypeScript, Tailwind CSS | Live/replayed map visualization, conflict/task/health monitoring, baseline-vs-EdgeFleet KPIs |
| **Packaging & Local Deployment** | Docker / Docker Compose | Reproducible multi-service container orchestration for local development and demo (Phase 13) |

---

## 11. Architecture Decisions Recorded in ADRs

During Roadmap item `1.6`, the foundational decisions below were intentionally held open for formal ADR evaluation under item `1.7`. Those decisions are now **Accepted** in [docs/decisions/](decisions/README.md) (detailed implementation remains pending in Phases `2`–`12`):

| Decision Area | Resolved Outcome (Summary) | ADR Reference | Implementation Phase |
|---------------|----------------------------|---------------|----------------------|
| **Simulation execution model** | Fixed-step discrete-time 6-stage tick pipeline | [ADR-001](decisions/ADR-001-simulation-execution-model.md) | Phase 2 (`2.5`) |
| **Grid coordinates & movement** | Top-left `(0, 0)`, `(x, y)` / `grid[y][x]`, 4-connected + Manhattan A* | [ADR-002](decisions/ADR-002-grid-coordinates-and-movement.md) | Phase 2 (`2.2`), Phase 4 (`4.1`–`4.3`) |
| **Robot footprint & collision semantics** | `1x1` cell occupancy + vertex, edge-swap, obstacle, stationary invariants | [ADR-003](decisions/ADR-003-robot-footprint-and-collision.md) | Phase 2 (`2.2`), Phase 6 (`6.1`) |
| **Simulation time and tick scheduling** | Monotonic integer `tick`, frozen snapshots, sorted `robot_id`, causal P2P delay | [ADR-004](decisions/ADR-004-simulation-time-and-scheduling.md) | Phase 2 (`2.5`), Phase 5 (`5.8`) |
| **Time-window reservation granularity** | Dual vertex `(cell, tick)` + canonical edge `(min(A, B), max(A, B), tick)` (`H = 5`) | [ADR-011](decisions/ADR-011-vertex-and-edge-reservation-semantics.md) (supersedes [ADR-005](decisions/ADR-005-reservation-strategy.md)) | Phase 6 (`6.3`) |
| **P2P transport: QUIC vs WebRTC** | QUIC (`aioquic`) for networked MVP behind abstract `P2PTransport` | [ADR-006](decisions/ADR-006-p2p-transport.md) | Phase 5 (`5.3`–`5.5`) |
| **Message serialization format** | UTF-8 JSON with typed envelope validation behind `MessageCodec` | [ADR-007](decisions/ADR-007-message-serialization.md) | Phase 5 (`5.1`–`5.2`) |
| **Decentralized task-allocation algorithm** | Fixed-membership majority quorum (`Q = floor(N/2)+1`) + lease-protected epochs (`N >= 3` for 1-crash tolerance) | [ADR-014](decisions/ADR-014-fixed-membership-majority-quorum-ownership.md) (supersedes [ADR-013](decisions/ADR-013-exclusive-task-ownership-and-lease-protocol.md) / [ADR-012](decisions/ADR-012-task-ownership-lifecycle-and-partition-policy.md) / [ADR-008](decisions/ADR-008-decentralized-task-allocation.md)) | Phase 7 (`7.2`–`7.7`) |
| **Simulation process topology** | Single-process logical agent isolation with QUIC migration path | [ADR-009](decisions/ADR-009-simulation-process-topology.md) | Phase 2–3 (`3.1`, `3.7`) |
| **Benchmark methodology details** | Paired multi-seed (`N = 10`, median $R_i$ primary) Stop-and-Wait vs. EdgeFleet suite | [ADR-010](decisions/ADR-010-benchmark-methodology.md) | Phase 12 (`12.1`–`12.12`) |

---

## 12. Architectural Diagrams

### 12.1 High-Level System Component Diagram

```mermaid
flowchart TB
    subgraph CoordPlane["Decentralized Coordination Plane & Simulation Runtime"]
        Sim["Warehouse Simulation Engine (Execution Authority & Safety Invariants)"]
        A1["Robot Agent 1 (Decision Authority: Planner, P2P, Edge AI)"]
        A2["Robot Agent 2 (Decision Authority: Planner, P2P, Edge AI)"]
        A3["Robot Agent 3 (Decision Authority: Planner, P2P, Edge AI)"]
        A4["Robot Agent N (Decision Authority: Planner, P2P, Edge AI)"]

        A1 <-->|"Direct P2P"| A2
        A2 <-->|"Direct P2P"| A4
        A3 <-->|"Direct P2P"| A4
        A1 <-->|"Direct P2P"| A3
        A1 <-->|"Proposed Actions & World Obs"| Sim
        A2 <-->|"Proposed Actions & World Obs"| Sim
        A3 <-->|"Proposed Actions & World Obs"| Sim
        A4 <-->|"Proposed Actions & World Obs"| Sim
    end

    subgraph ObsPlane["Observability Plane (One-Way Telemetry & Analytics)"]
        MQTT["MQTT Broker (Telemetry Transport)"]
        Ingest["Telemetry Consumer & Metrics Service"]
        DB[("PostgreSQL (Historical Runs & Metrics)")]
        Cache[("Redis (Optional Cache)")]
        MQTT -->|"Consume Telemetry"| Ingest
        Ingest -->|"Persist Events & Metrics"| DB
        Ingest <-.->|"Optional"| Cache
    end

    subgraph MgmtPlane["Operator Management Plane (No Robot Control)"]
        UI["Next.js Fleet Dashboard (UI: Config, Tasks & Observability)"]
        API["FastAPI Backend (Scenario Config, Start/Stop, Task Ingress, Read APIs)"]
        UI <-->|"Management & Read Requests"| API
    end

    Sim -->|"One-Way Telemetry"| MQTT
    A1 -.->|"One-Way Telemetry"| MQTT
    A2 -.->|"One-Way Telemetry"| MQTT
    API -->|"Scenario Config, Start/Stop & Unallocated Tasks"| Sim
    API <-->|"Read Historical Results"| DB
```

### 12.2 Decentralized Coordination Plane Diagram

```mermaid
flowchart LR
    subgraph Agent1["Robot Agent 1 (Decision Authority)"]
        S1["Local State & Occupancy"]
        P1["Local Planner (A* / Dijkstra)"]
        N1["Conflict & Task Negotiator"]
        M1["Optional Edge AI + Fallback"]
        S1 --> P1 --> N1
        M1 -.->|"Heuristic Hints"| P1
        M1 -.->|"ETA / Cost Hints"| N1
    end

    subgraph Agent2["Robot Agent 2 (Decision Authority)"]
        S2["Local State & Occupancy"]
        P2["Local Planner (A* / Dijkstra)"]
        N2["Conflict & Task Negotiator"]
        M2["Optional Edge AI + Fallback"]
        S2 --> P2 --> N2
        M2 -.->|"Heuristic Hints"| P2
        M2 -.->|"ETA / Cost Hints"| N2
    end

    N1 <-->|"P2P State, Intents, Reservations, Claims"| N2
    SimExec["Simulation Engine (Execution Authority: Validates & Applies Steps)"]
    N1 -->|"Proposed Step"| SimExec
    N2 -->|"Proposed Step"| SimExec
    SimExec -->|"Accepted State & Tick Obs"| S1
    SimExec -->|"Accepted State & Tick Obs"| S2
```

### 12.3 Observability Plane Diagram

```mermaid
flowchart LR
    PlaneA["Plane A: Robot Agents & Simulation Engine"] -->|"Non-blocking Telemetry"| Pub["Telemetry Publisher"]
    Pub -->|"Publish Topics"| Broker["MQTT Broker"]
    Broker -->|"Subscribe"| Ingest["Monitoring Backend (FastAPI)"]
    Ingest -->|"Persist Events & Metrics"| PG[("PostgreSQL")]
    Ingest <-.->|"Optional Live Cache"| Red[("Redis")]
    Ingest -->|"Read APIs"| Dash["Next.js Fleet Dashboard"]
    Op["Operator / Fleet Manager"] -->|"View KPIs & Map"| Dash
```

### 12.4 Agent-to-Agent Conflict Negotiation Sequence

```mermaid
sequenceDiagram
    participant A1 as Robot Agent 1
    participant P2P as P2P Layer (Simulated Faults)
    participant A2 as Robot Agent 2
    participant Sim as Simulation Engine

    A1->>A1: Plan local route & lookahead cells
    A2->>A2: Plan local route & lookahead cells
    A1->>P2P: Broadcast intent & reservation request (Seq, Tick, TTL)
    P2P->>A2: Deliver A1 intent/reservation
    A2->>P2P: Broadcast intent & reservation request (Seq, Tick, TTL)
    P2P->>A1: Deliver A2 intent/reservation
    A1->>A1: Detect time-window cell/swap conflict
    A2->>A2: Detect time-window cell/swap conflict
    A1->>P2P: Propose/evaluate deterministic priority tie-break
    A2->>P2P: Confirm yield or proceed via deterministic rule
    Note over A1,A2: Higher-priority agent holds reservation; yielding agent waits or replans
    A1->>Sim: Submit step into contested cell
    A2->>Sim: Submit wait or alternate detour step
    Sim->>Sim: Verify zero collision invariant & advance tick
```

### 12.5 Decentralized Task Allocation Flow

```mermaid
sequenceDiagram
    participant Op as Operator / Scenario Source
    participant Sim as Shared Task Environment
    participant A1 as Robot Agent 1
    participant A2 as Robot Agent 2
    participant P2P as P2P Layer

    Op->>Sim: Inject unallocated task (Pickup, Drop-off, Priority)
    Sim-->>A1: Task visible in environment
    Sim-->>A2: Task visible in environment
    A1->>A1: Evaluate battery, availability, local ETA, workload
    A2->>A2: Evaluate battery, availability, local ETA, workload
    A1->>P2P: Broadcast task claim / bid (Cost, ID, Seq)
    A2->>P2P: Broadcast task claim / bid (Cost, ID, Seq)
    P2P->>A1: Deliver peer claim
    P2P->>A2: Deliver peer claim
    Note over A1,A2: Deterministic tie-breaking selects single owner without central allocator
    A1->>P2P: Broadcast acceptance confirmation
    A1->>Sim: Record task accepted & begin path planning
```

### 12.6 Telemetry and Dashboard Data Flow

```mermaid
flowchart TB
    Sim["Simulation Engine (Tick & World Events)"] -->|"One-Way Snapshot + Events"| Pub["Telemetry Publisher"]
    Agents["Robot Agents (Health, Intents, Conflicts)"] -->|"One-Way Status Snapshots"| Pub
    Pub -->|"Async Publish"| MQTT["MQTT Broker"]
    MQTT -->|"Consume"| Backend["Monitoring / FastAPI Backend"]
    Backend -->|"Write Runs, Events, Metrics"| PG[("PostgreSQL")]
    Backend -->|"Read APIs (Telemetry & Metrics)"| Dash["Next.js Dashboard"]
    Dash -->|"Operator Management: Scenario / Start-Stop / Task Ingress"| Backend
    Backend -->|"Config, Controls & Unallocated Tasks (No Robot Selection)"| Sim
```

### 12.7 Trust Boundary Diagram

```mermaid
flowchart TB
    Op["Operator Browser"] -->|"TB1: Schema & AuthN/AuthZ"| API["FastAPI Backend"]
    API <-->|"TB2: Parameterized Queries & Least-Privilege Creds"| DB[("PostgreSQL / Optional Redis")]
    API -->|"Run Config & Unallocated Tasks"| Sim["Simulation Engine (TB6: Invariant Enforcement)"]

    subgraph IsolatedA1["TB4: Agent 1 Isolation"]
        A1["Robot Agent 1"]
    end
    subgraph IsolatedA2["TB4: Agent 2 Isolation"]
        A2["Robot Agent 2"]
    end

    A1 <-->|"TB3: P2P Untrusted Network (Seq, Tick, TTL, Validation)"| A2
    A1 -->|"TB6: Proposed Action"| Sim
    A2 -->|"TB6: Proposed Action"| Sim
    Sim -->|"TB5: Read-Only Telemetry"| MQTT["MQTT Broker"]
    A1 -.->|"TB5: Read-Only Telemetry"| MQTT
    MQTT -->|"TB5: Consumer Validation"| API
```

### 12.8 Failure and Recovery Interaction Diagram

```mermaid
flowchart TD
    Fault{"Fault Event Detected"}
    Fault -->|"P2P Timeout / Partition"| P2PRec["Mark Peer Stale -> Expire Old Reservations -> Hold Before Shared Zones"]
    P2PRec -->|"Reconnect"| P2PSync["Reconcile Sequence-Numbered Snapshots -> Resume Coordination"]

    Fault -->|"Robot Crash / Low Battery"| FailRec["Transition Agent to Failed/Offline -> Clear Reservations -> Release Task"]
    FailRec -->|"Healthy Peers"| Reassign["Decentralized Task Reallocation & Obstacle Avoidance Around Stalled Unit"]

    Fault -->|"Dynamic Obstacle"| ObsRec["Update Local Occupancy -> Cancel Obsolete Reservations -> Local A* / Dijkstra Replan"]
    ObsRec -->|"No Valid Path"| SafeStop["Safe Halt & Flag Task for Reassignment"]

    Fault -->|"MQTT / API / DB / UI Outage"| ObsDeg["Degrade Observability or Ingress Only -> Active Plane A Coordination Continues"]
    Fault -->|"Simulation Engine Failure"| SimStop["Halt Tick Execution -> Agents Cannot Advance -> Surface Error for Restart"]
```

---

## 13. Architecture Quality and Consistency Audit

- [x] **Consistent with `PRODUCT_SPEC.md`:** Covers every capability (`FR-001`–`FR-048`), workflow (`1`–`8`), non-functional boundary (`NFR-001`–`NFR-010`), and evaluation requirement.
- [x] **Consistent with `ROADMAP.md` stack:** Uses only Python, FastAPI, A* & Dijkstra, `scikit-learn`, `XGBoost`, direct P2P, MQTT, PostgreSQL, optional Redis, Next.js, TypeScript, Tailwind CSS, and Docker / Docker Compose.
- [x] **P2P separate from MQTT:** P2P handles Plane A robot coordination; MQTT handles Plane B observability only.
- [x] **Dashboard is not a central controller:** Provides observability and operator management ingress (scenario config, start/stop, unallocated task submission) only; never steers robot movement or selects task owners.
- [x] **FastAPI does not decide robot movement or task owners:** Submits scenarios/unallocated tasks only; allocation and planning stay decentralized.
- [x] **Simulation execution separated from fleet intelligence:** Simulation Engine enforces world invariants and executes ticks; Robot Agents own planning, negotiation, and task bidding.
- [x] **Task allocation remains decentralized:** No central allocator; Fixed-Membership Majority Quorum (`Q = floor(N / 2) + 1`) + Lease-Protected Epoch Bid-and-Claim protocol is recorded in [ADR-014](decisions/ADR-014-fixed-membership-majority-quorum-ownership.md) (superseding [ADR-013](decisions/ADR-013-exclusive-task-ownership-and-lease-protocol.md), [ADR-012](decisions/ADR-012-task-ownership-lifecycle-and-partition-policy.md), and [ADR-008](decisions/ADR-008-decentralized-task-allocation.md); implementation pending Phase `7`).
- [x] **AI predictions non-mandatory for safety:** Simulation invariants and conflict resolution operate independently of ML predictions with deterministic non-ML fallbacks.
- [x] **Foundational decisions formally recorded in ADRs:** `ADR-001`–`ADR-014` (`ADR-005` superseded by `ADR-011`, `ADR-008` superseded by `ADR-012` → `ADR-013` → `ADR-014`, `ADR-006` and `ADR-010` amended `2026-12-13`) resolve simulation, coordinate, footprint, scheduling, dual vertex/edge reservation, transport, serialization, majority-quorum allocation, topology, and benchmark choices while implementation remains pending in Phases `2`–`12`.
- [x] **Failure boundaries explicit:** Every component and Plane A/B failure mode defines impact and recovery without halting decentralized coordination on observability loss.
