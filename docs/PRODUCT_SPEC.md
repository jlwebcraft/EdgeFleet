# EdgeFleet — Product Specification

**Project:** EdgeFleet — Edge-AI Based Distributed Fleet Coordination for Autonomous Mobile Robots (AMRs) in Smart Warehouses
**Problem Statement:** SIH26123 · Smart Automation · Software (Smart India Hackathon 2026)
**Team:** ALPHACODERS_LJIET (Team ID: 165693)
**Status:** Specification (`ROADMAP.md` Item 1.5 — Planned System; application components are **not yet implemented**)
**Single Source of Truth:** [ROADMAP.md](../ROADMAP.md)

---

## 1. Product Context

### 1.1 Problem Background

Modern warehouses increasingly rely on Autonomous Mobile Robots (AMRs) to transport inventory between storage zones, pickup stations, and drop-off stations. When multiple AMRs operate in shared aisles and intersections, coordinating movement and task execution becomes critical to safety and throughput.

Traditional centralized or **Stop-and-Wait** coordination approaches either route every movement decision through a central server—creating a single point of failure and communication bottleneck—or force robots to halt conservatively whenever another robot occupies or approaches a shared zone. In dense or dynamic environments, Stop-and-Wait coordination causes unnecessary waiting, aisle congestion, inefficient task completion, and poor scalability as fleet size grows.

### 1.2 Proposed Solution

EdgeFleet addresses SIH26123 through a **software-first, decentralized fleet-coordination and warehouse simulation platform**. Rather than relying on a central movement authority, each AMR operates an independent local coordination agent that plans routes, detects potential conflicts, exchanges state directly with peers over peer-to-peer (P2P) messaging, negotiates right-of-way, claims tasks, and adapts locally to obstacles, communication delays, and robot failures.

Backend services, telemetry transport, databases, and the monitoring dashboard exist strictly as **observability, configuration, and management support layers**—they must never become the central decision-maker for robot movement or peer conflict resolution.

---

## 2. Product Objective

EdgeFleet's objective is to deliver a reproducible, software-first warehouse simulation and distributed AMR coordination platform demonstrating:

- **Decentralized multi-robot coordination:** Autonomous robot agents executing local decision cycles without a central fleet planner.
- **Collision avoidance:** Predictive conflict checking and simulation-enforced safety preventing inter-robot and obstacle collisions.
- **Deadlock detection and resolution:** Decentralized detection of wait-for cycles or gridlock and bounded recovery without human intervention.
- **Dynamic task allocation:** Peer-coordinated task claiming, priority handling, workload balancing, and reassignment upon failure.
- **Multi-agent path planning:** Grid-based shortest-path planning (A* and Dijkstra) with dynamic local rerouting.
- **Peer-to-peer state sharing:** Direct exchange of versioned, freshness-checked robot position, intent, route, task, and health state.
- **Edge intelligence and local predictions:** Optional local ML predictions (ETA, congestion, battery, task duration) evaluated against non-ML baselines with safe fallbacks.
- **Fault tolerance:** Safe, graceful degradation during temporary communication loss, network partitions, stale state, dynamic obstacles, and robot failures.
- **Warehouse fleet monitoring:** Real-time and historical observability of fleet state, conflicts, events, and baseline comparisons via a web dashboard.

### 2.1 Primary SIH Evaluation Targets (To Be Validated)

The following targets from [ROADMAP.md](../ROADMAP.md) define success criteria for future evaluation phases. **They are engineering targets to measure honestly once implemented, not existing achievements:**

1. **Zero inter-robot collisions** across the defined simulation evaluation suite.
2. **At least 20% reduction in total task completion time** compared with a fair Stop-and-Wait baseline under identical maps, workloads, robot counts, and simulation conditions.

---

## 3. Target Users and Personas

### 3.1 Warehouse Operators

- **Responsibilities:** Monitor day-to-day warehouse traffic, submit transport tasks or scenarios, watch for blocked aisles or stalled robots, and intervene when an unrecoverable fault occurs.
- **Current Problems:** Lack of visibility into why robots stop or stall in shared aisles; inability to distinguish temporary yielding from deadlocks or failed units.
- **Needs from EdgeFleet:** Clear live view of robot locations, active tasks, alerts, and safe manual task/scenario submission without needing to micromanage robot paths.
- **Value-Providing Features:** Live warehouse map visualization, robot status indicators, conflict/deadlock alerts, blocked-aisle notifications, and event timeline.

### 3.2 Fleet Managers

- **Responsibilities:** Evaluate fleet efficiency, balance task throughput against robot utilization and battery life, compare coordination strategies, and plan fleet scaling.
- **Current Problems:** Excessive idle waiting under Stop-and-Wait policies; lack of quantitative, reproducible comparisons across traffic densities and failure conditions.
- **Needs from EdgeFleet:** Accurate performance metrics, baseline-vs-EdgeFleet comparisons, scenario replayability, and visibility into bottlenecks and task reassignments.
- **Value-Providing Features:** Benchmark runner, KPI dashboard (completion time, waiting time, throughput, utilization, collisions, deadlocks), run history, and exportable evaluation metrics.

### 3.3 Warehouse Workers

- **Responsibilities:** Load and unload goods at pickup and drop-off stations and work safely alongside active AMRs in shared aisles.
- **Current Problems:** Unpredictable robot stops, blocked station approaches, or sudden route changes caused by uncoordinated congestion or temporary obstacles in aisles.
- **Needs from EdgeFleet:** Predictable robot yielding around stations, safe stopping/rerouting when aisles become obstructed, and clear status visibility near workstations.
- **Value-Providing Features:** Dynamic obstacle detection and rerouting, collision-free station queueing/yielding, and robot availability/fault status visibility.

### 3.4 System Integrators

- **Responsibilities:** Configure warehouse maps and fleet scenarios, integrate telemetry/APIs with external observability tooling, inspect architectural boundaries, and validate fault tolerance before field adaptation.
- **Current Problems:** Tightly coupled centralized controllers that break under partial network loss, opaque decision logic, and non-reproducible simulation runs.
- **Needs from EdgeFleet:** Deterministic, seed-reproducible simulation, modular transport/planning abstractions, explicit message schemas, clean REST/MQTT observability interfaces, and documented Architecture Decision Records (ADRs).
- **Value-Providing Features:** Configurable grid maps and fault-injection scenarios, decoupled P2P transport interface, FastAPI monitoring APIs, MQTT telemetry schemas, Dockerized setup, and ADR documentation.

---

## 4. Product Capabilities (Planned)

All capabilities described below are **planned** across [ROADMAP.md](../ROADMAP.md) Phases 2–12 and are not yet implemented.

### A. Decentralized Robot Coordination

- Each AMR runs its own independent software agent with local state, perception, planning, and negotiation logic.
- Agents execute local decision cycles independently of any central fleet planner.
- FastAPI, PostgreSQL, Redis, MQTT, and the dashboard must not act as a central movement control plane.

### B. Peer-to-Peer State Sharing

Robots exchange state directly with peers, including:

- **Robot position:** Current grid location and motion state.
- **Movement intent:** Planned next action/step, heading/goal, and priority context.
- **Current task status:** Active task ID, lifecycle state, and progress stage.
- **Planned route/trajectory:** Upcoming sequence of cells/steps and associated reservation horizon.
- **Battery and health information:** Remaining battery level, fault flags, and operational health.
- **Availability:** Current lifecycle state (e.g., idle, assigned, navigating, blocked, charging, failed, offline).

**State Freshness and Versioning:** Because P2P messages can arrive late, out of order, duplicated, or be dropped during network partitions, every shared state payload must carry identity, timestamps/simulation ticks, sequence/version numbers, and expiry/TTL metadata. Agents must reject stale or duplicate updates and treat expired peer information safely rather than acting on outdated positions or reservations.

### C. Path Planning

- **Algorithms:** Support both **Dijkstra** (reference optimal search) and **A\*** (heuristic-guided search with an admissible heuristic for the chosen movement model).
- **Occupancy-Grid Navigation:** Represent traversable cells, static obstacles, pickup/drop-off stations, and dynamically observed obstructions on a discrete warehouse grid.
- **Obstacle Avoidance:** Prevent planned routes from traversing static obstacles or known occupied/blocked cells.
- **Dynamic Rerouting:** Recompute local routes when a planned path becomes blocked by dynamic obstacles, unresponsive robots, or unresolvable peer conflicts, with deterministic tie-breaking and safe handling of unreachable destinations.

### D. Conflict Negotiation

- **Collision Prediction:** Detect potential same-cell overlaps, crossing trajectories, edge swaps, and footprint/time-window overlaps before executing steps.
- **Time-Window Reservations:** Maintain local reservation tables (or equivalent time-indexed claims) with explicit expiry and peer-visible state.
- **Right-of-Way Negotiation:** Use deterministic priority and tie-breaking rules so peers independently converge on compatible yield/proceed outcomes without central arbitration.
- **Conflict Resolution:** Enforce safe waiting/yielding and explicit movement grants; an agent must never step into a known conflicting reservation.
- **Deadlock Detection & Recovery:** Detect wait-for cycles or gridlock conditions across peers and execute decentralized recovery (e.g., priority-based backoff, yielding, and route replanning) with bounded retries.

### E. Dynamic Task Allocation

- **Task Assignment:** Announce pending pickup-and-delivery tasks and allow eligible robots to claim/bid based on distance/ETA, availability, battery/health, current workload, and task priority.
- **Deterministic Ownership:** Prevent duplicate task ownership and resolve simultaneous peer claims deterministically.
- **Task Reassignment:** Automatically release and reassign tasks when an assigned robot fails, disconnects past timeout, loses route reachability, or is superseded by higher-priority work.
- **Workload Balancing:** Distribute tasks across healthy agents without inducing excessive task churn.

### F. Edge Intelligence

Planned local predictive capabilities (evaluated using scikit-learn and/or XGBoost):

- **ETA Prediction:** Estimate arrival time along candidate routes accounting for expected traffic delays.
- **Congestion Prediction:** Predict localized aisle or intersection congestion to inform route selection.
- **Battery Prediction:** Estimate energy consumption for candidate tasks/routes and trigger low-battery safe behaviour.
- **Task-Duration Prediction:** Estimate full task completion duration to improve task-allocation decisions.

**Mandatory Safety & Value Guardrails:**

1. Machine learning is **never mandatory** for safety-critical movement or collision avoidance. Simulation collision safety and conflict negotiation must hold independently of any ML output.
2. Every ML model must be benchmarked against a simpler non-ML baseline on held-out simulation data. Models that do not provide measurable value over the baseline must be removed or disabled.
3. Every agent must fall back safely to deterministic non-ML heuristics if a model is missing, inputs are invalid, confidence is low, or inference fails.

### G. Fault Tolerance

- **Communication Interruption & Partitions:** Continue safe local operation (conservative holding, reservation expiry, local obstacle safety) when peers become unreachable, and reconcile state cleanly upon reconnect.
- **Robot Failure:** Detect crashed, depleted, or unresponsive robots via heartbeats/health timeouts, propagate failure status, and trigger task recovery.
- **Dynamic Obstacles:** Detect newly blocked cells or unexpected obstructions and trigger local replanning or safe halting when no path exists.
- **Stale Peer Information:** Reject expired/out-of-order peer updates and prevent stale reservations from permanently blocking shared cells.
- **Fail-Safe Stopping:** Where safe movement cannot be verified (e.g., partition ambiguity or completely blocked paths), robots must deliberately stop rather than risk collisions.

### H. Fleet Monitoring Dashboard

- **Visualized State:** Live warehouse map showing robot positions, planned routes, current intents, time-window reservations, conflict zones, task assignments, battery/health status, and peer/network connectivity status.
- **Operational Observability:** Task queue/lifecycle table, robot detail views, alert feed, and event timeline for conflicts, deadlocks, reroutes, network faults, and recoveries.
- **Performance Analytics:** Display run-level KPIs and side-by-side comparisons between Stop-and-Wait baseline runs and EdgeFleet runs.
- **Architectural Constraint:** The dashboard is strictly an observer and scenario/task management interface; it must never serve as a hidden central robot movement controller.

---

## 5. MVP Definition

The MVP is a **demonstrable, software-first prototype** focused on verifiable decentralized coordination rather than industrial hardware deployment.

### 5.1 Essential MVP Functionality (Initial Demonstrable Prototype)

- Deterministic, seed-reproducible Python grid-based warehouse simulation separating simulation ticks from wall-clock time.
- Configurable warehouse maps with traversable cells, static obstacles, pickup stations, and drop-off stations.
- At least **3–4 independently operating robot agents** with isolated local state (position, battery, health, availability, intent, route).
- Pickup-and-delivery task lifecycle (`created`, `assigned`, `accepted`, `in_progress`, `completed`, `failed`/`cancelled`).
- Local A* and Dijkstra occupancy-grid path planning with dynamic rerouting.
- Direct P2P state/intent exchange over a transport abstraction with sequence/versioning, TTL, and simulated network faults (latency, loss, temporary disconnection).
- Predictive conflict detection, deterministic right-of-way negotiation, time-window reservations, and decentralized deadlock detection/recovery enforcing zero collisions.
- Decentralized dynamic task allocation with duplicate-claim prevention and failure reassignment.
- Basic fault injection (blocked aisle/dynamic obstacle, robot failure, temporary peer disconnection).
- Fair Stop-and-Wait baseline implementation and automated metric collection/comparison.
- Core fleet monitoring dashboard displaying live/replayed map state, robot/task status, alerts, and baseline-vs-EdgeFleet metrics.

### 5.2 Advanced Functionality (Subsequent Development Phases)

- Fleet scaling evaluation at **10 and 25+ robots** across light, normal, and heavy traffic benchmarks.
- Full edge-intelligence pipeline (reproducible episode logging, non-ML baselines, scikit-learn/XGBoost ETA/congestion/battery/duration models, measurable uplift verification).
- Extended network stress suite (jitter, packet duplication, reordering, multi-way partitions).
- Full observability and persistence stack (FastAPI read/management APIs, MQTT telemetry pipeline, PostgreSQL persistence, optional Redis caching where justified, Docker Compose one-command local demo).
- Automated multi-seed statistical benchmark reporting and plots (`docs/EVALUATION.md`).

### 5.3 Optional Future Extensions (Post-Prototype)

- ROS 2 / Gazebo simulation bridge.
- Hardware abstraction adapters for physical AMR testing.
- External commercial Warehouse Management System (WMS) connectors.
- Multi-floor or continuous-kinematics navigation extensions.

---

## 6. User Workflows

### Workflow 1: Warehouse Initialization and Robot Registration

- **Trigger:** Operator or benchmark runner starts a simulation run with a selected map configuration, seed, and fleet size.
- **Participating Components:** Simulation runner, warehouse map loader, robot agent instances, P2P discovery/transport layer, telemetry publisher (if enabled).
- **Expected Behaviour:** Simulator validates map geometry, stations, and spawn cells; initializes independent robot agents with unique IDs, starting positions, and initial battery/health; agents initialize local occupancy maps and establish peer awareness via P2P discovery.
- **Successful Outcome:** Simulation enters ready state with all configured robots registered, localized on the grid, and reachable by peers without a central planner assigning initial routes.
- **Relevant Failure Scenarios:** Invalid map configuration (overlapping obstacles/stations, insufficient spawn cells), duplicate robot IDs, or initial peer-discovery timeout.

### Workflow 2: Task Creation and Decentralized Task Allocation

- **Trigger:** Scenario generator or operator injects one or more pickup-and-delivery tasks (with locations and priority).
- **Participating Components:** Task source/scenario runner, eligible robot agents, P2P messaging layer.
- **Expected Behaviour:** Task availability is announced; eligible robots evaluate feasibility (availability, battery sufficiency, distance/ETA, current workload, priority) locally and exchange claim/bid messages; deterministic tie-breaking selects a single owner, which confirms acceptance and transitions the task to `assigned`/`accepted`.
- **Successful Outcome:** Each feasible task is owned by exactly one healthy robot without central allocation or duplicate execution.
- **Relevant Failure Scenarios:** Simultaneous claims by multiple robots, no eligible robot available (low battery or all busy), or task claiming message dropped during transmission.

### Workflow 3: Robot Path Planning and Movement

- **Trigger:** An agent holds an accepted task (to pickup station, then to drop-off station) or needs to relocate to a safe/charging zone.
- **Participating Components:** Robot agent, local path planner (A* / Dijkstra), local occupancy grid, P2P state broadcaster, simulator step validator.
- **Expected Behaviour:** Agent computes a collision-free route on its local grid, broadcasts its updated planned route/intent and reservations to peers, verifies the next step has no conflicting peer reservation, and submits its move to the simulation step.
- **Successful Outcome:** Robot progresses deterministically along valid traversable cells, completes pickup and drop-off, and transitions task status to `completed`.
- **Relevant Failure Scenarios:** Destination unreachable due to static layout, stale local map, or simulator rejecting an invalid step.

### Workflow 4: Two Robots Approaching a Restricted Area and Negotiating Right-of-Way

- **Trigger:** Two or more robots predict overlapping trajectories or time-window reservations in a narrow aisle or intersection.
- **Participating Components:** Conflicting robot agents, predictive conflict detector, reservation table, P2P negotiation protocol.
- **Expected Behaviour:** Agents detect the future cell/edge-swap conflict from peer route/reservation broadcasts, apply deterministic right-of-way/priority rules via P2P negotiation, grant passage to the higher-priority robot, and cause the yielding robot to wait in a safe cell or replan an alternate route.
- **Successful Outcome:** Both robots traverse the contested area sequentially with zero collisions and zero deadlocks.
- **Relevant Failure Scenarios:** Simultaneous conflicting reservations arriving out of order, asymmetric state views due to latency, or a wait-for cycle forming (escalating to decentralized deadlock recovery).

### Workflow 5: Blocked Aisle Detection and Dynamic Rerouting

- **Trigger:** A dynamic obstacle or stalled unit blocks a cell along a robot's active route.
- **Participating Components:** Affected robot agent, local perception module, path planner, P2P state broadcaster.
- **Expected Behaviour:** Robot detects the newly occupied/blocked cell via local perception or peer alert, updates its local occupancy map, cancels obsolete future reservations, invokes dynamic rerouting around the obstruction, and broadcasts the revised route to peers.
- **Successful Outcome:** Robot safely avoids the obstacle and reaches its destination via an alternate valid path, or halts safely and flags the task if all routes are blocked.
- **Relevant Failure Scenarios:** All paths to destination become blocked, rapid oscillation between two alternate paths, or delayed obstacle observation causing temporary waiting.

### Workflow 6: Robot Failure Followed by Task Reassignment

- **Trigger:** An active robot experiences a simulated crash, hardware fault, or critical battery depletion while holding an incomplete task.
- **Participating Components:** Failed robot agent (if still able to emit fault status), peer robot agents, heartbeat/health monitor, task-allocation protocol.
- **Expected Behaviour:** Peers detect the missing heartbeat or failure state, clear the failed robot's expired reservations safely, mark its incomplete task as eligible for recovery/reassignment, and re-allocate the task among healthy peers using the decentralized allocation protocol.
- **Successful Outcome:** Failed robot stops safely (or is isolated), its task is picked up and completed by another healthy robot, and fleet operation continues without central intervention.
- **Relevant Failure Scenarios:** Failed robot stops in a narrow bottleneck aisle (requiring peers to reroute around it), duplicate reassignment claims, or no healthy robot available to take over.

### Workflow 7: Temporary Communication Loss and Recovery

- **Trigger:** Simulated network fault introduces packet loss, high latency, or a temporary partition isolating one or more robots.
- **Participating Components:** Partitioned robot agent(s), peer agents, simulated network layer, P2P timeout/heartbeat manager.
- **Expected Behaviour:** Affected robots detect peer heartbeat timeouts and mark peer state as stale/expired; robots restrict movement to locally verified safe cells/valid unexpired reservations and avoid entering unconfirmed shared zones blindly; when communication resumes, sequence/version numbers reconcile latest state and expired reservations are cleared.
- **Successful Outcome:** Zero collisions occur during the partition, and normal cooperative coordination resumes automatically after reconnection.
- **Relevant Failure Scenarios:** Extended partition causing tasks to time out and be reassigned, conflicting reservations held before partition, or burst duplicate messages upon reconnect.

### Workflow 8: Fleet Manager Monitoring Performance Through the Dashboard

- **Trigger:** Fleet manager opens the monitoring dashboard for an active or completed simulation run.
- **Participating Components:** Simulation/agents, MQTT telemetry transport (or run export), FastAPI backend, PostgreSQL (when enabled), Next.js monitoring dashboard.
- **Expected Behaviour:** Telemetry and run data flow from the simulation to backend persistence/APIs; the dashboard renders live/replayed robot positions, routes, reservations, task statuses, alerts, and side-by-side Stop-and-Wait vs EdgeFleet KPIs without issuing movement commands to robots.
- **Successful Outcome:** Fleet manager diagnoses bottlenecks, inspects conflict/recovery events, and compares measurable performance across runs.
- **Relevant Failure Scenarios:** Telemetry lag, backend/database temporarily unavailable (simulation must continue unaffected), or empty/error run states in UI.

---

## 7. Functional Requirements

Priorities: **Must** (required for MVP/core validity), **Should** (important for full prototype targets), **Could** (desirable enhancement).

### 7.1 Warehouse Simulation

| ID | Requirement | Priority | Target Phase |
|----|-------------|----------|--------------|
| FR-001 | The simulator shall load and validate 2D grid warehouse maps specifying dimensions, traversable cells, static obstacles, pickup stations, and drop-off stations. | Must | Phase 2 |
| FR-002 | The simulator shall separate discrete simulation time (ticks/steps) from wall-clock time. | Must | Phase 2 |
| FR-003 | The simulator shall support deterministic, repeatable runs given an identical scenario configuration and random seed. | Must | Phase 2 |
| FR-004 | The simulator shall enforce collision and boundary constraints independently of robot AI/ML predictions and record any collision or invalid-move event. | Must | Phase 2 / 6 |
| FR-005 | The simulator shall support deterministic injection of dynamic obstacles, robot faults, and task arrivals during a run. | Must | Phase 2 / 9 |

### 7.2 Robot Agents

| ID | Requirement | Priority | Target Phase |
|----|-------------|----------|--------------|
| FR-006 | Each robot agent shall maintain isolated local state including pose/position, battery level, health status, availability state, current task, intent, and local occupancy view. | Must | Phase 3 |
| FR-007 | Each robot agent shall execute its local perception, planning, negotiation, and movement decision cycle without invoking a central fleet planner. | Must | Phase 3 |
| FR-008 | Each robot agent shall support explicit lifecycle states (`idle`, `assigned`, `navigating`, `blocked`, `charging`, `failed`, `offline` as applicable) with valid state transitions. | Must | Phase 3 |
| FR-009 | Each robot agent shall version its local state snapshots so peers can detect stale or out-of-order state updates. | Must | Phase 3 |
| FR-010 | At least 3–4 independent robot agents shall be able to operate concurrently within the same simulation scenario; the architecture shall support testing larger fleets (10 and 25+ robots). | Must | Phase 3 / 12 |

### 7.3 Path Planning

| ID | Requirement | Priority | Target Phase |
|----|-------------|----------|--------------|
| FR-011 | The navigation module shall implement Dijkstra pathfinding on the warehouse occupancy grid. | Must | Phase 4 |
| FR-012 | The navigation module shall implement A* pathfinding using an admissible heuristic matched to the selected grid movement model. | Must | Phase 4 |
| FR-013 | Path planners shall avoid static obstacles and known blocked cells, compute route costs, and return an explicit no-path result when destinations are unreachable. | Must | Phase 4 |
| FR-014 | Each robot agent shall validate its planned route before moving and trigger local replanning when a planned cell becomes blocked or unavailable. | Must | Phase 4 |
| FR-015 | Path planners shall produce deterministic routes under identical inputs through explicit tie-breaking rules. | Must | Phase 4 |

### 7.4 Peer-to-Peer Communication

| ID | Requirement | Priority | Target Phase |
|----|-------------|----------|--------------|
| FR-016 | Robot agents shall communicate directly with peers through a transport-agnostic P2P messaging interface. | Must | Phase 5 |
| FR-017 | Inter-agent messages shall follow versioned, validated schemas covering identity, position, intent, task status, planned route/trajectory, battery/health, availability, reservations, negotiation, and acknowledgements. | Must | Phase 5 |
| FR-018 | Every P2P message shall include message identity, timestamp/simulation tick, sequence/version number, and TTL/expiry metadata. | Must | Phase 5 |
| FR-019 | Agents shall detect and safely discard duplicate, malformed, expired, or out-of-order peer messages. | Must | Phase 5 |
| FR-020 | The simulation shall include a configurable network fault layer capable of injecting latency, jitter, packet loss, duplication, reordering, and temporary partitions. | Must | Phase 5 |

### 7.5 Conflict Negotiation

| ID | Requirement | Priority | Target Phase |
|----|-------------|----------|--------------|
| FR-021 | Agents shall perform predictive conflict detection across planned routes and time windows for same-cell conflicts, crossing paths, and edge swaps. | Must | Phase 6 |
| FR-022 | Agents shall maintain time-window reservations with explicit expiry and share relevant reservation state with peers. | Must | Phase 6 |
| FR-023 | Agents shall resolve conflicting movement intents via a decentralized peer negotiation protocol using deterministic right-of-way and tie-breaking rules. | Must | Phase 6 |
| FR-024 | An agent shall wait or yield rather than entering a cell covered by a known valid conflicting peer reservation. | Must | Phase 6 |
| FR-025 | Agents shall detect multi-robot wait-for deadlocks and execute decentralized deadlock recovery (yielding, backoff, and/or rerouting) with bounded retries. | Must | Phase 6 |

### 7.6 Task Allocation

| ID | Requirement | Priority | Target Phase |
|----|-------------|----------|--------------|
| FR-026 | Tasks shall represent pickup location, drop-off location, priority, estimated work/metadata, and explicit lifecycle states (`created`, `assigned`, `accepted`, `in_progress`, `completed`, `failed`/`cancelled`). | Must | Phase 2 / 7 |
| FR-027 | Robots shall allocate pending tasks through a decentralized peer protocol considering robot availability, battery/health, distance/ETA, workload, and task priority. | Must | Phase 7 |
| FR-028 | Under fixed run membership `M` and quorum `Q = floor(N / 2) + 1`, the task-allocation mechanism shall enforce at most one confirmed `TaskOwnershipCertificate` per `(task_id, ownership_epoch)` and epoch-fenced execution (given durable single votes, stated lease/clock/restart assumptions, and sim/authenticated peer identities), preventing duplicate execution in connected and single-crash modes (`N >= 3`) while blocking allocation in `< Q` partitions (`ADR-014`). | Must | Phase 7 |
| FR-029 | Tasks shall be eligible for automatic peer reassignment at `ownership_epoch + 1` after lease expiry or verified failure when an assigned robot fails, disconnects past lease expiry, or loses route reachability, provided `>= Q` healthy members of fixed `M` remain connected (`N >= 3` for single-crash reassignment, `ADR-014`). | Must | Phase 7 |
| FR-030 | Task allocation shall include anti-churn safeguards so minor cost fluctuations do not cause continuous task swapping. | Should | Phase 7 |

### 7.7 Edge Intelligence

| ID | Requirement | Priority | Target Phase |
|----|-------------|----------|--------------|
| FR-031 | The simulation shall support logging reproducible episode features and ground-truth outcomes for ETA, congestion, battery, and task duration. | Should | Phase 8 |
| FR-032 | Simple non-ML baselines shall be implemented and measured for each prediction target before evaluating ML models. | Should | Phase 8 |
| FR-033 | Local predictive models (scikit-learn / XGBoost) for ETA, congestion, battery, and/or task duration shall execute locally per agent without requiring a central inference server. | Should | Phase 8 |
| FR-034 | When predictive models are enabled, each predictive component shall fall back safely to its non-ML baseline upon missing models, invalid inputs, low confidence, or inference exceptions. | Must | Phase 8 |
| FR-035 | Any predictive model retained in the system must demonstrate measurable improvement over its non-ML baseline in held-out evaluation scenarios; models failing to add value shall be excluded. | Must | Phase 8 |

### 7.8 Fault Tolerance

| ID | Requirement | Priority | Target Phase |
|----|-------------|----------|--------------|
| FR-036 | Agents shall detect peer unreachability via heartbeats/timeouts and mark stale peer state as expired. | Must | Phase 5 / 9 |
| FR-037 | During communication loss or network partitions, isolated agents shall execute safe local behaviour (halting before unverified shared zones, stopping active task execution at `owner_stop_deadline`, and refusing new claims when `< Q` peers of fixed `M` are reachable, `ADR-014`). | Must | Phase 9 |
| FR-038 | Expired reservations and expired lease-backed task claims held by failed or disconnected robots shall be automatically cleared after configured lease timeouts, with simulation execution rejecting proposals carrying expired ownership epochs so healthy majorities (`>= Q`) can advance epochs safely (`ADR-011`, `ADR-014`). | Must | Phase 9 |
| FR-039 | Upon robot failure or battery depletion below safe threshold, the robot shall transition to a safe non-navigating state and release incomplete tasks for reassignment. | Must | Phase 9 |
| FR-040 | Upon dynamic obstacle detection, affected robots shall halt safely or reroute around the obstruction and broadcast updated local occupancy warnings if configured. | Must | Phase 6 / 9 |

### 7.9 Dashboard and Observability

| ID | Requirement | Priority | Target Phase |
|----|-------------|----------|--------------|
| FR-041 | Backend APIs (FastAPI) and telemetry transport (MQTT) shall expose simulation run metadata, robot state snapshots, tasks, events, alerts, and metrics strictly for observability and run/scenario configuration. | Must | Phase 10 |
| FR-042 | The dashboard shall render the warehouse grid map with live or replayed robot positions, planned routes, active intents/reservations, and conflict zones. | Must | Phase 11 |
| FR-043 | The dashboard shall display task queue/assignment status, robot detail health/battery/network views, and an alerts/events timeline. | Must | Phase 11 |
| FR-044 | The dashboard shall display computed performance metrics and support comparing Stop-and-Wait baseline runs against EdgeFleet runs. | Must | Phase 11 |
| FR-045 | The dashboard and backend shall render explicit loading, empty, disconnected, and error UI states or API responses without crashing or interrupting ongoing simulation coordination. | Should | Phase 11 |

### 7.10 Benchmarking

| ID | Requirement | Priority | Target Phase |
|----|-------------|----------|--------------|
| FR-046 | The platform shall implement a fair, documented Stop-and-Wait baseline operating under identical maps, robot counts, initial conditions, task sets, seeds, and simulation rules. | Must | Phase 12 |
| FR-047 | The benchmarking suite shall support standardized scenarios across light, normal, and heavy traffic, narrow aisles, intersections, blocked aisles, urgent tasks, and network stress. | Must | Phase 12 |
| FR-048 | The benchmark runner shall execute multi-seed trials and export machine-readable results containing all defined metrics and variability statistics. | Must | Phase 12 |

---

## 8. Non-Functional Requirements

> **Simulation vs. Real-World Boundary:** All performance, timing, and safety validations in this project apply to the **software simulation environment** unless future physical hardware integration is explicitly undertaken and tested. Simulated collision-free navigation and network-fault resilience do not substitute for physical kinematics, LiDAR/sensor noise calibration, braking physics, and industrial safety certification (e.g., ISO 3691-4) on physical AMRs.

| ID | Category | Requirement | Priority |
|----|----------|-------------|----------|
| NFR-001 | Safety | Simulation safety invariants (no cell overlap, no obstacle traversal, no illegal edge swaps) shall be enforced deterministically by the simulation engine regardless of ML predictions or P2P message loss. | Must |
| NFR-002 | Reliability | The simulation and agent loop shall handle malformed messages, missing ML models, and temporary backend/MQTT unavailability without crashing or hanging indefinitely. | Must |
| NFR-003 | Deterministic Simulation | Given identical maps, initial states, task workloads, fault schedules, and random seeds, simulation outcomes and recorded metrics shall be repeatable across runs. | Must |
| NFR-004 | Performance | Simulation stepping, path planning, and conflict checks shall execute fast enough on standard development hardware to complete multi-seed benchmark suites within practical development iteration times (exact step-time budgets to be measured in Phase 4/12 rather than assumed). | Should |
| NFR-005 | Scalability | The coordination design shall avoid $O(N^2)$ central bottlenecks and support evaluating fleets progressing from 3–4 robots to 10 and 25+ robots where practical. | Should |
| NFR-006 | Network Resilience | Decentralized coordination shall remain safe under simulated packet loss, message duplication, reordering, latency, and temporary partitions, degrading throughput gracefully rather than causing collisions. | Must |
| NFR-007 | Maintainability | Code modules shall be statically typed, documented, single-purpose, and accompanied by automated unit and integration tests. | Must |
| NFR-008 | Observability | Every conflict, deadlock, reroute, task reassignment, robot failure, and network fault event shall emit structured, timestamped logs/telemetry with simulation tick and robot IDs. | Must |
| NFR-009 | Reproducibility | All benchmark scripts, scenario definitions, seeds, dependencies, and setup steps shall be version-controlled so an independent developer can reproduce reported metrics from a clean clone. | Must |
| NFR-010 | Security | External API inputs and inter-agent messages shall be validated/sanitized; management APIs exposed beyond localhost shall enforce authentication/authorization; secrets and credentials shall never be committed to source control. | Must |

---

## 9. Performance and Evaluation

### 9.1 Evaluation Methodology

Evaluation compares **Traditional Stop-and-Wait coordination** against **EdgeFleet decentralized coordination** under strictly identical experimental conditions:

- Identical warehouse grid maps and static obstacle layouts.
- Identical robot counts, starting positions, and initial battery/health states.
- Identical task workloads (pickup/drop-off coordinates, arrival ticks, priorities).
- Identical dynamic obstacle and network/robot fault schedules.
- Identical simulation step semantics, speed/move rules, and termination criteria.
- Repeated multi-seed trials reporting sample count, central tendency, and variability.

### 9.2 Evaluation Metrics

Exact mathematical formulas and aggregation scripts will be finalized in Roadmap item `12.3`; each metric is defined below:

| Metric | Unit | Measurement Definition |
|--------|------|------------------------|
| **Collision count** | count | Total inter-robot cell-overlap or edge-swap violations detected by the simulation safety verifier during a run. |
| **Deadlock count** | count | Total multi-robot wait-for cycle or gridlock events detected during a run (distinguishing resolved vs. unresolved deadlocks). |
| **Total task completion time** | simulation ticks (or equivalent sim-seconds) | Total simulation time elapsed from scenario start until all scheduled tasks reach terminal state (`completed` or explicitly failed). |
| **Average waiting time** | ticks / robot or ticks / task | Mean simulation ticks robots spend idle-blocked waiting for shared cells, peer yields, or deadlock resolution while assigned active tasks. |
| **Throughput** | tasks / simulated hour (or tasks / 1,000 ticks) | Completed tasks divided by total simulated evaluation duration. |
| **Robot utilization** | percentage (%) | Proportion of total simulation ticks a robot spends actively executing tasks (`navigating`/loading/unloading) versus idle/blocked/offline. |
| **Distance travelled** | grid cells (or meters if mapped) | Total movement steps/distance traversed across all robots during the run. |
| **Battery consumption** | % or energy units | Total battery/energy expended across the fleet during the run. |
| **Replanning count** | count | Number of times robots recompute routes mid-task due to conflicts, deadlocks, or dynamic obstacles. |
| **Task reassignment count** | count | Number of times assigned tasks are released and reassigned due to failures, timeouts, or priority changes. |
| **Network-related events** | count | Counts of P2P messages sent, dropped, delayed, duplicated, rejected as stale/expired, and peer timeout/partition transitions. |

### 9.3 Primary SIH Target Calculations

1. **Zero Collisions Target:**
   Validated only if $\text{Collision count} = 0$ across every scenario in the explicitly defined and reported evaluation test suite (covering normal traffic, heavy traffic, narrow aisles, intersections, swaps, and fault-injection suites). Any uncovered scenario or limitation must be explicitly reported.

2. **20% Completion-Time Improvement Target:**
   Calculated per matched `(scenario, fleet_size, seed)` pair where both runs complete all tasks with zero collisions and no external infrastructure interruption as:
   `R_i = ((T_baseline_i - T_edgefleet_i) / T_baseline_i) * 100`
   Evaluated using the **median of paired `R_i`** across all `N = 10` predetermined pairs ([ADR-010](decisions/ADR-010-benchmark-methodology.md)). The target may be claimed as passed **only when all 10 predetermined pairs are valid**, `median(R_1..R_10) >= 20%`, and `Collision count == 0`. If any run times out or fails, the incomplete result must be preserved, completion rates disclosed separately, and the 20% target must **not** be claimed as passed.

**No fabricated results:** No benchmark numbers exist at this stage. Actual measurements, sample counts, and any missed targets will be reported honestly in `docs/EVALUATION.md` (Phase 12).

---

## 10. Scope Boundaries

### 10.1 In Scope (EdgeFleet Platform)

- Software-first deterministic Python warehouse simulation.
- Decentralized AMR coordination agents and local decision logic.
- Occupancy-grid path planning (A* and Dijkstra) and dynamic rerouting.
- Direct P2P inter-agent communication and simulated network-fault injection.
- Predictive conflict detection, right-of-way negotiation, and deadlock recovery.
- Decentralized dynamic task allocation and fault reassignment.
- Edge-AI local predictions (only where measurably superior to non-ML baselines, with fallbacks).
- Read-oriented FastAPI backend, MQTT monitoring telemetry, PostgreSQL persistence, optional Redis cache (where justified), and Next.js fleet monitoring dashboard.
- Fair Stop-and-Wait baseline comparison and reproducible benchmarking suite.

### 10.2 Out of Scope for Initial MVP

- Manufacturing or assembling physical AMR hardware.
- Purchasing physical robotics hardware, sensors, or warehouse testbeds.
- Mandatory ROS 2 or Gazebo integration (documented as an optional future extension).
- Production deployment inside a live commercial warehouse facility.
- Integration with commercial Warehouse Management Systems (WMS / ERP).
- Hardware-specific motor controllers, LiDAR/IMU drivers, or embedded firmware.

---

## 11. Technical Direction and Deferred Decisions

### 11.1 Preserved Technical Direction (from `ROADMAP.md`)

- **Core Simulation, Agents, Algorithms & ML:** Python (custom deterministic Python grid simulator; ROS 2 / Gazebo optional future work).
- **Path Planning:** A* and Dijkstra on occupancy-grid representation.
- **Edge / Local Prediction:** `scikit-learn` and `XGBoost` (only where measurable uplift over non-ML baselines is verified).
- **Robot-to-Robot Coordination:** Direct P2P messaging.
- **Telemetry / Monitoring Transport:** MQTT (monitoring/observability only, not coordination control).
- **Backend API:** FastAPI.
- **Persistent Storage:** PostgreSQL.
- **Cache / Live-State Support:** Redis (only where justified).
- **Monitoring Dashboard:** Next.js, TypeScript, Tailwind CSS.
- **Packaging / Deployment:** Docker and Docker Compose.

### 11.2 Architectural Decisions (Initially Deferred in 1.5; Recorded in 1.7)

At the time of initial specification (`1.5`), the technical choices below were intentionally left open for [ARCHITECTURE.md](ARCHITECTURE.md) (`1.6`) and formal ADRs (`1.7`). They are now **Accepted** in [docs/decisions/](decisions/README.md), while code implementation remains pending in their designated phases:

| Decision Area | Open Choice / Question (Historical) | Accepted ADR Resolution | Implementation Target |
|---------------|-------------------------------------|-------------------------|-----------------------|
| P2P Transport Protocol | QUIC vs WebRTC for direct robot-to-robot messaging | [ADR-006](decisions/ADR-006-p2p-transport.md) (`Accepted`: QUIC / `aioquic` behind `P2PTransport`) | Phase 5 (`5.3`–`5.5`) |
| Message Serialization Format | JSON vs MessagePack vs Protobuf (or equivalent) | [ADR-007](decisions/ADR-007-message-serialization.md) (`Accepted`: UTF-8 JSON behind `MessageCodec`) | Phase 5 (`5.1`–`5.2`) |
| Grid Movement Convention | 4-connected vs 8-connected movement, turn costs, coordinate origin | [ADR-002](decisions/ADR-002-grid-coordinates-and-movement.md) (`Accepted`: Top-left `(x, y)`, 4-connected) | Phase 2 (`2.2`), Phase 4 (`4.1`–`4.3`) |
| Robot Footprint Model | Single-cell vs multi-cell/radius footprint and safety buffer semantics | [ADR-003](decisions/ADR-003-robot-footprint-and-collision.md) (`Accepted`: `1x1` cell + collision invariants) | Phase 2 (`2.2`), Phase 6 (`6.1`) |
| Time-Window Resolution Strategy | Reservation horizon length, discrete tick windows vs intervals | [ADR-011](decisions/ADR-011-vertex-and-edge-reservation-semantics.md) (supersedes [ADR-005](decisions/ADR-005-reservation-strategy.md); `Accepted`: Dual vertex + undirected edge) | Phase 6 (`6.3`) |
| Decentralized Task Allocation Algorithm | Contract Net / auction bidding vs distributed claiming/gossip | [ADR-014](decisions/ADR-014-fixed-membership-majority-quorum-ownership.md) (supersedes [ADR-013](decisions/ADR-013-exclusive-task-ownership-and-lease-protocol.md) / [ADR-012](decisions/ADR-012-task-ownership-lifecycle-and-partition-policy.md) / [ADR-008](decisions/ADR-008-decentralized-task-allocation.md); `Accepted`: Fixed-membership majority quorum `Q = floor(N/2)+1`) | Phase 7 (`7.2`–`7.7`) |

---

## 12. Assumptions and Risks

### 12.1 Confirmed Requirements vs. Assumptions vs. Unresolved Decisions

- **Confirmed Requirements:** Decentralized local agent control, observability-only dashboard/backend, zero-collision safety invariant independent of ML, fair Stop-and-Wait comparison, deterministic seeded simulation, and testable functional/non-functional criteria in Sections 7–9.
- **Assumptions:** Listed in Section 12.2 below; subject to validation during simulation design and benchmarking.
- **Resolved Architectural Decisions:** Listed in Section 11.2 above and recorded in [docs/decisions/](decisions/README.md) (`ADR-001`–`ADR-014`, implementation pending). Remaining low-level security/wire-schema details are deferred to their respective implementation phases.

### 12.2 Explicit Assumptions

1. **Grid-Based Simulation Abstraction:** Warehouse space is modeled as a discrete 2D occupancy grid with discrete simulation ticks rather than continuous-time rigid-body physics in the initial prototype.
2. **Bounded Speed and Kinematics:** Initial simulation assumes uniform or discrete-step grid motion without modeling wheel slip, motor torque, or physical braking distances.
3. **Simulated Network Faults:** Peer communication faults (latency, jitter, packet loss, partitions) are modeled within a simulated network layer rather than physical RF interference testing.
4. **Local Sensor Abstraction:** Local perception provides bounded-range or cell-level obstacle/neighbor detection rather than raw point-cloud processing.

### 12.3 Known Product Risks and Mitigations

| Risk | Impact | Planned Mitigation |
|------|--------|--------------------|
| Imperfect or stale peer information | Agents act on outdated positions/reservations, risking conflicts or deadlocks | Versioned state, TTL expiry, conservative fail-safe holding when peer state expires |
| Communication delays and partitions | Delayed negotiation grants reduce throughput or stall intersections | Timeout-bounded reservations, safe local fallback behaviour, partition recovery |
| Conflicting movement intentions | Simultaneous claims on narrow aisles or swaps cause collisions or gridlock | Deterministic priority tie-breaking, simulation-level safety enforcement, cycle detection |
| Dynamic obstacles | Previously valid paths become blocked mid-execution | Local perception + dynamic replanning + peer obstacle alerts |
| Simultaneous task claims | Two robots attempt to execute the same pickup/delivery task | Deterministic conflict resolution on claims and explicit acceptance confirmation |
| Robot or network failures | Assigned tasks remain stranded or stalled robots block aisles | Heartbeat health monitoring, automatic task reassignment, rerouting around stalled units |
| Fleet-size scaling complexity | Message overhead and negotiation contention rise non-linearly at 10–25+ robots | Neighborhood-scoped P2P sharing, bounded reservation horizons, benchmark profiling |
| Unreliable ML predictions | Poor ETA/congestion/battery predictions degrade routing or allocation | Mandatory non-ML baselines, ML-free collision safety, confidence/fallback guards, prune non-beneficial models |

---

## 13. Specification Acceptance Checklist

- [x] **AC-01:** Product context, SIH26123 metadata, and core decentralized-vs-observability objective are clearly defined (Sections 1–2).
- [x] **AC-02:** Realistic target users and personas (Warehouse Operators, Fleet Managers, Warehouse Workers, System Integrators) are documented with responsibilities, problems, needs, and value features (Section 3).
- [x] **AC-03:** All required product capabilities (A–H, including safety guardrails on Edge Intelligence and observer-only dashboard constraints) are specified (Section 4).
- [x] **AC-04:** Essential MVP functionality, subsequent advanced functionality, and optional future extensions are explicitly separated (Section 5).
- [x] **AC-05:** At least 8 end-to-end workflows are documented with trigger, participating components, expected behaviour, successful outcome, and failure scenarios (Section 6).
- [x] **AC-06:** Functional requirements (`FR-001`–`FR-048`) are uniquely numbered, prioritized, organized across all 10 required categories, and testable (Section 7).
- [x] **AC-07:** Non-functional requirements (`NFR-001`–`NFR-010`) cover all 10 quality attributes and explicitly distinguish simulated vs. physical robot performance (Section 8).
- [x] **AC-08:** Performance evaluation methodology, identical comparison constraints, 11 metrics, zero-collision validation rules, and the 20% improvement formula are documented without fabricated results (Section 9).
- [x] **AC-09:** In-scope and out-of-scope boundaries for the initial MVP are explicit (Section 10).
- [x] **AC-10:** Established technology direction is preserved, foundational architectural decisions initially deferred in `1.5` are cross-referenced to `ADR-001`–`ADR-014` (`1.7`), and assumptions/risks are separated from confirmed requirements (Section 12).
