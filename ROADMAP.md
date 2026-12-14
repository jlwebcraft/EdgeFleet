# EdgeFleet — SIH26123 Development Roadmap

**Project:** EdgeFleet — Edge-AI Based Distributed Fleet Coordination for Autonomous Mobile Robots (AMRs) in Smart Warehouses  
**Hackathon:** Smart India Hackathon 2026  
**Problem Statement:** SIH26123 · Smart Automation · Software  
**Team:** ALPHACODERS_LJIET · **Team ID:** 165693

> **Purpose:** This is the single source of truth for implementation progress. Work through the roadmap in order unless a dependency requires otherwise. A checkbox may be marked complete only when the item is implemented, its acceptance criteria have been checked, and the verification evidence is reported. Do not tick an item merely because files or placeholder code were created.

---

## 0. Product definition and engineering rules

### Product objective

Build a software-first, reproducible warehouse simulation and fleet-coordination platform in which multiple autonomous robot agents make local decisions and coordinate with peers. The system must demonstrate path planning, peer-to-peer state exchange, conflict/deadlock resolution, dynamic task allocation, edge-side predictions, fault tolerance, and a monitoring dashboard.

The dashboard and persistence services are observability/supporting layers. They must not become a central decision-maker for robot movement or peer conflict resolution.

### Core project targets

- **Zero inter-robot collisions** in the defined and reported simulation evaluation suite.
- **At least 20% reduction in total task completion time** against the Stop-and-Wait baseline on comparable workloads.
- Demonstrate graceful operation during temporary communication loss, dynamic obstacles, task changes, and robot failures.
- Test increasing fleet sizes, starting with 3–4 robots and progressing to 10 and 25+ where practical.

These are evaluation targets, not results to assume. Record actual measurements, scenarios, and limitations.

### Technology direction

Use these as the intended stack. Where a choice is still open, record the decision and rationale in `docs/decisions/` before committing to it.

- Simulation, robot agents, algorithms, APIs and ML: **Python**
- Backend API: **FastAPI**
- Path planning: **A\*** and **Dijkstra**; occupancy-grid representation
- Edge/local prediction: **scikit-learn** and **XGBoost**, only where prediction adds measurable value
- Robot-to-robot coordination: direct **P2P messaging** (evaluate QUIC vs WebRTC and select one)
- Telemetry/monitoring transport: **MQTT**; MQTT is not the robot coordination control plane
- Persistent data: **PostgreSQL**
- Real-time cache/state support: **Redis**, only where justified
- Dashboard: **Next.js, TypeScript, Tailwind CSS**
- Packaging/deployment: **Docker / Docker Compose**
- Initial simulator: custom deterministic Python grid simulator; ROS 2 / Gazebo integration is optional future work, not a prerequisite for the core prototype

### Non-negotiable engineering rules

- Keep robot decisions local and peer coordination decentralized. Do not silently route all movement decisions through FastAPI, PostgreSQL, Redis, MQTT, or the dashboard.
- Separate simulation time from wall-clock time. The simulator must support deterministic runs with fixed seeds.
- Make the Stop-and-Wait baseline and EdgeFleet use the same maps, tasks, robot counts, and evaluation conditions.
- Enforce collision safety in the simulation independently of AI predictions. ML predictions may inform decisions but must never be the sole safety mechanism.
- Define message schemas, state freshness, timeouts, duplicate handling, and failure behaviour explicitly.
- Avoid placeholder implementations, fake metrics, hard-coded successful outcomes, and tests that only assert constants.
- Keep modules typed, documented, testable, and reasonably small. Add focused tests with each meaningful feature.
- Do not add infrastructure or dependencies without a clear use case. Record material architecture decisions as ADRs.
- Never claim a check passed unless its command was run and the observed result was inspected.

### Progress policy

- `[ ]` Not complete.
- `[x]` Complete only after implementation, acceptance checks, and evidence are all present.
- If an item is partly done, leave it unchecked and describe the remaining work in the task report or an issue.
- If the implementation changes scope or architecture, update this roadmap and document the reason before proceeding.
- At the end of every task, report: files changed, behaviour implemented, commands/tests run, results, known gaps, and roadmap checkboxes changed.

---

## 1. Repository foundation and project specifications

- [x] 1.1 Inspect the repository, current Git state, configured remotes, existing files, and available runtime/tool versions before editing.
- [x] 1.2 Identify and load the installed **`gravitas`** Antigravity skill. Read its actual `SKILL.md` and any required references/agent instructions; do not assume a particular Gravitas distribution or invent its workflow. If it is missing or cannot be loaded, report that clearly and stop before repository mutations.
- [x] 1.3 Establish the project conventions required by Gravitas: read-before-write, task scope, implementation plan proportional to risk, verification evidence, and honest reporting of incomplete checks.
- [x] 1.4 Add the initial repository documentation: `README.md`, this `ROADMAP.md`, and `docs/` structure.
- [x] 1.5 Write the product requirements and MVP scope in `docs/PRODUCT_SPEC.md`.
- [x] 1.6 Document the high-level architecture, trust boundaries, data flows, and decentralized-vs-observability separation in `docs/ARCHITECTURE.md`.
- [x] 1.7 Create an ADR process and record key decisions, including simulation model, grid/coordinate conventions, time model, P2P transport selection, message serialization, task-allocation strategy, and benchmark methodology.
- [x] 1.8 Set up Python project configuration, dependency pinning/constraints, formatting, linting, type checking, and test configuration.
- [x] 1.9 Add `.gitignore`, environment-variable examples, and safe configuration handling. Do not commit secrets or local environment files.
- [x] 1.10 Add a minimal CI workflow to install dependencies and run the agreed quality/test commands.
- [x] 1.11 Verify a clean setup from the documented instructions and record the exact commands/results.

**Exit criteria:** A new contributor can understand the product, install the Python project, run its checks, and identify the architectural boundaries. Gravitas use is confirmed from the installed skill itself.

## 2. Domain model and simulation foundation

- [x] 2.1 Define typed domain models for warehouse maps, cells, obstacles, stations, robots, robot state, tasks, paths, reservations, messages, and simulation events.
- [x] 2.2 Define coordinate conventions, grid indexing, units, robot footprint, movement directions, and simulation tick semantics.
- [x] 2.3 Implement warehouse-map loading and validation, including dimensions, traversable cells, static obstacles, pickup stations, and drop-off stations.
- [x] 2.4 Implement reproducible warehouse scenario generation with configurable maps and random seeds.
- [x] 2.5 Implement the simulation clock, event model, and deterministic step/update loop.
- [x] 2.6 Implement robot initialization, pose/state updates, battery state, current task, path, and availability.
- [x] 2.7 Implement task definitions and task lifecycle states (created, assigned, accepted, in progress, completed, failed/cancelled).
- [x] 2.8 Implement a basic simulator runner and command-line entry point.
- [x] 2.9 Add unit tests for model validation, map loading, simulation stepping, task lifecycle, and deterministic repeatability.
- [ ] 2.10 Add a simple 2D grid visualizer or renderable state export for debugging the simulation.

**Exit criteria:** A deterministic warehouse scenario can be loaded, several robots and tasks can be created, and simulation state advances correctly with tests covering the core model.

## 3. Robot agents and local state

- [ ] 3.1 Implement an independent robot-agent abstraction with its own local state and decision cycle.
- [ ] 3.2 Implement local perception of the robot's map/occupancy information and nearby robot/obstacle state.
- [ ] 3.3 Implement local intent representation (goal, next action, planned route, priority, status, timestamp/version).
- [ ] 3.4 Implement local state snapshots and state versioning so stale or out-of-order information can be detected.
- [ ] 3.5 Implement robot lifecycle and availability transitions, including idle, assigned, navigating, blocked, charging, failed, and offline states as applicable.
- [ ] 3.6 Ensure each agent can run its decision cycle without invoking a central fleet planner.
- [ ] 3.7 Add tests proving that agents maintain separate local state and can operate independently.

**Exit criteria:** At least three robot agents can be instantiated and stepped independently in the same simulation.

## 4. Path planning and warehouse navigation

- [ ] 4.1 Implement a reusable grid graph and neighbour-generation rules.
- [ ] 4.2 Implement and test Dijkstra pathfinding.
- [ ] 4.3 Implement and test A* pathfinding with an admissible heuristic for the selected movement model.
- [ ] 4.4 Support blocked cells, static obstacles, unreachable destinations, and route-cost calculation.
- [ ] 4.5 Implement route validation and safe next-step selection.
- [ ] 4.6 Add route replanning when a path becomes blocked or the local map changes.
- [ ] 4.7 Add tests for shortest paths, obstacle avoidance, no-path cases, tie-breaking, and deterministic results.
- [ ] 4.8 Benchmark A* and Dijkstra on representative warehouse maps and document the trade-offs.

**Exit criteria:** Robots can independently plan and follow valid paths between stations in obstacle-filled maps.

## 5. Peer-to-peer communication and shared state

- [ ] 5.1 Define versioned, validated message schemas for robot identity, position, intent, task status, planned route/trajectory, battery/health, availability, reservations, negotiation, and acknowledgements.
- [ ] 5.2 Define message identity, timestamps, sequence/version numbers, expiry/TTL, and duplicate/out-of-order handling.
- [ ] 5.3 Define a transport interface so agent logic is independent of the selected network transport.
- [ ] 5.4 Evaluate QUIC and WebRTC for direct robot-to-robot communication; record the selected transport and rationale in an ADR.
- [ ] 5.5 Implement direct peer-to-peer state and intent exchange between robot agents.
- [ ] 5.6 Implement peer discovery/connection management appropriate to the simulation and selected transport.
- [ ] 5.7 Implement timeouts, retry/backoff, heartbeat/health checks, stale-state rejection, and reconnect behaviour.
- [ ] 5.8 Implement a simulated network layer for controlled latency, jitter, packet loss, duplication, reordering, and temporary partitions.
- [ ] 5.9 Ensure agents can continue safe local behaviour when a peer is temporarily unreachable.
- [ ] 5.10 Add integration tests for multi-agent exchanges and network fault scenarios.

**Exit criteria:** Robot agents exchange state directly with peers, detect stale/missing messages, and do not require a central service to make local movement decisions.

## 6. Conflict detection, negotiation, and deadlock handling

- [ ] 6.1 Define collision semantics for robot footprints, same-cell conflicts, edge swaps, crossing paths, and time-based overlap.
- [ ] 6.2 Implement predictive conflict detection using planned paths/trajectories and time windows.
- [ ] 6.3 Implement local reservation tables or equivalent time-window reservations with expiry and peer-visible reservation state.
- [ ] 6.4 Define deterministic right-of-way and priority rules, including tie-breaking so peers reach compatible outcomes.
- [ ] 6.5 Implement a peer negotiation protocol for conflicting movement intents.
- [ ] 6.6 Implement safe waiting/yielding and controlled movement grants; an agent must not move into a known conflicting reservation.
- [ ] 6.7 Implement deadlock detection for wait-for cycles or equivalent gridlock conditions.
- [ ] 6.8 Implement decentralized deadlock recovery (for example, priority-based yielding/backoff and route replanning) with bounded retry behaviour.
- [ ] 6.9 Add dynamic-obstacle detection and local rerouting.
- [ ] 6.10 Add adversarial tests for head-on encounters, intersections, narrow aisles, swaps, multi-robot contention, simultaneous requests, stale reservations, and deadlock recovery.
- [ ] 6.11 Verify zero inter-robot collisions across the defined safety test suite and report any scenario not covered.

**Exit criteria:** Conflict detection and negotiation prevent unsafe simultaneous movement in the tested scenarios, and deadlock cases are detected and resolved or safely reported.

## 7. Dynamic task allocation and reassignment

- [ ] 7.1 Define task requirements, pickup/drop-off locations, priority, deadlines (if used), estimated work, and task state transitions.
- [ ] 7.2 Define a decentralized task-allocation mechanism and document its assumptions and tie-breaking rules in an ADR.
- [ ] 7.3 Implement task announcement, bidding/claiming or the selected peer-allocation protocol, acceptance, and assignment confirmation.
- [ ] 7.4 Include distance/ETA, robot availability, battery/health, workload, and task priority in allocation decisions where appropriate.
- [ ] 7.5 Prevent duplicate task ownership and handle simultaneous claims deterministically.
- [ ] 7.6 Implement reassignment after robot failure, task timeout, unavailable route, or changed priority.
- [ ] 7.7 Implement workload balancing without creating excessive task churn.
- [ ] 7.8 Add tests for contention, duplicate claims, unavailable robots, priority tasks, reassignment, and recovery after failure.

**Exit criteria:** Tasks can be allocated, accepted, completed, and reassigned through peer coordination without a central allocator deciding every assignment.

## 8. Edge intelligence and predictive models

- [ ] 8.1 Define prediction targets, available input features, data provenance, inference location, and evaluation metrics for ETA, congestion, battery, and task duration.
- [ ] 8.2 Build a reproducible data-generation/logging pipeline from simulation episodes.
- [ ] 8.3 Create simple non-ML baselines for each prediction target before training ML models.
- [ ] 8.4 Implement ETA prediction and evaluate it against held-out simulation scenarios.
- [ ] 8.5 Implement congestion prediction and evaluate its usefulness for local route choices.
- [ ] 8.6 Implement battery/energy-consumption prediction or estimation and define low-battery behaviour.
- [ ] 8.7 Implement task-duration prediction if it improves allocation decisions.
- [ ] 8.8 Train and compare suitable scikit-learn/XGBoost models; persist model versions and evaluation results.
- [ ] 8.9 Package inference so each robot agent can use local predictions without a central inference dependency.
- [ ] 8.10 Implement safe fallback behaviour for missing models, invalid inputs, low confidence, or inference failure.
- [ ] 8.11 Verify that ML components improve measurable outcomes over the non-ML baseline; remove models that do not add value.

**Exit criteria:** Any included predictive model has reproducible training/evaluation evidence, documented limitations, and a safe non-ML fallback.

## 9. Fault tolerance and resilience

- [ ] 9.1 Define failure modes for robot crash, battery depletion, peer disconnection, delayed/lost messages, stale state, and simulator/service restart.
- [ ] 9.2 Implement robot failure detection and health-state propagation.
- [ ] 9.3 Implement safe local behaviour during communication loss and partition recovery.
- [ ] 9.4 Implement task recovery/reassignment after a robot becomes unavailable.
- [ ] 9.5 Ensure expired reservations and stale claims are eventually cleared safely.
- [ ] 9.6 Test dynamic obstacles, changing task priorities, burst traffic, network partitions, and recovery.
- [ ] 9.7 Document known limits and cases where the system deliberately stops rather than taking an unsafe action.

**Exit criteria:** Fault scenarios are reproducible, recovery behaviour is tested, and unsafe or unverifiable states fail safely.

## 10. Backend, persistence, and telemetry

- [ ] 10.1 Define the backend's limited responsibility: configuration, scenario/run management, read-oriented monitoring APIs, and task submission where needed; it must not centralize robot coordination.
- [ ] 10.2 Implement FastAPI application structure, configuration, health endpoints, and API versioning.
- [ ] 10.3 Design PostgreSQL schema for scenarios, simulation runs, robot snapshots/events, tasks, metrics, and model/evaluation metadata.
- [ ] 10.4 Add database migrations and repository/service boundaries.
- [ ] 10.5 Implement MQTT telemetry publishing/consumption for monitoring and observability only.
- [ ] 10.6 Define telemetry topics, payload schemas, QoS/retention choices, and event timestamps.
- [ ] 10.7 Add Redis only for a clearly defined transient cache or live-state use case; document its role and recovery behaviour.
- [ ] 10.8 Implement read APIs for runs, robot state, tasks, events, alerts, and metrics.
- [ ] 10.9 Implement run/scenario/task submission APIs without making the API server the fleet decision authority.
- [ ] 10.10 Add API, database, migration, and telemetry integration tests.

**Exit criteria:** The simulation can publish observable telemetry and the backend can expose run data without becoming a central coordination dependency.

## 11. Fleet monitoring dashboard

- [ ] 11.1 Create the Next.js + TypeScript + Tailwind application structure and shared UI conventions.
- [ ] 11.2 Design a clear fleet overview showing warehouse map, robot positions, paths, tasks, and robot status.
- [ ] 11.3 Visualize planned routes, current intents, reservations, conflict zones, and rerouting events.
- [ ] 11.4 Add task monitoring: queue, assignment, progress, completion, reassignment, and failures.
- [ ] 11.5 Add robot detail views for battery/health, availability, current task, route, and peer/network status.
- [ ] 11.6 Add alerts and event timeline for conflicts, deadlocks, network interruptions, failures, and recovery actions.
- [ ] 11.7 Add performance metrics: collision count, deadlocks, task completion time, average waiting time, throughput, robot utilization, distance travelled, battery consumption, and replanning count.
- [ ] 11.8 Add run/scenario selection and a way to compare baseline vs EdgeFleet results.
- [ ] 11.9 Ensure the dashboard is an observer/management interface, not a hidden central robot controller.
- [ ] 11.10 Add frontend tests and verify loading, empty, error, and live-update states.

**Exit criteria:** A user can observe a running simulation, understand robot/task/conflict state, and inspect measured performance without affecting decentralized decision logic.

## 12. Baseline, benchmarking, and evaluation

- [ ] 12.1 Specify a fair Stop-and-Wait baseline with documented rules and no unfair advantages/disadvantages.
- [ ] 12.2 Run baseline and EdgeFleet against identical maps, task sets, robot counts, seeds, and simulation conditions.
- [ ] 12.3 Define metric formulas and units for total task completion time, average waiting time, throughput, collisions, deadlocks, utilization, distance, battery use, and replanning.
- [ ] 12.4 Build automated benchmark scenarios for light, normal, and heavy traffic.
- [ ] 12.5 Add scenarios for narrow aisles, intersections, blocked aisles, urgent tasks, uneven workloads, and dynamic obstacles.
- [ ] 12.6 Add network stress scenarios for latency, packet loss, jitter, duplication, and temporary disconnection.
- [ ] 12.7 Run repeated trials with multiple seeds and report sample counts and variability.
- [ ] 12.8 Measure and report whether the zero-collision target is met in the test suite.
- [ ] 12.9 Measure and report whether EdgeFleet achieves at least 20% lower total task completion time than Stop-and-Wait on the stated workloads.
- [ ] 12.10 Investigate regressions and bottlenecks; optimize only with before/after evidence.
- [ ] 12.11 Export machine-readable results and generate plots/tables for the final demonstration.
- [ ] 12.12 Document experimental setup, results, limitations, and reproducibility instructions in `docs/EVALUATION.md`.

**Exit criteria:** Performance claims are supported by repeatable, comparable benchmark runs. Targets that are not achieved are stated honestly with supporting results.

## 13. Integration, packaging, and deployment

- [ ] 13.1 Define supported local development and demonstration configurations.
- [ ] 13.2 Add Dockerfiles and Docker Compose services for the components that require containers.
- [ ] 13.3 Add health checks, startup ordering, persistent volumes where needed, and safe default configuration.
- [ ] 13.4 Provide `.env.example` files with placeholders only and validate required configuration at startup.
- [ ] 13.5 Add one documented command/workflow to launch the complete local demonstration.
- [ ] 13.6 Verify a clean clone can build and launch the system using the documentation.
- [ ] 13.7 Run end-to-end tests from scenario creation through robot coordination, telemetry, dashboard visualization, and benchmark export.
- [ ] 13.8 Check logs, errors, resource use, and recovery after component restart.

**Exit criteria:** The complete prototype can be launched reproducibly on a clean development machine and the end-to-end demo works.

## 14. Security, quality, and final readiness

- [ ] 14.1 Validate and sanitize external API inputs and inter-agent messages.
- [ ] 14.2 Apply sensible authentication/authorization to management APIs if exposed beyond localhost; keep secrets out of source control.
- [ ] 14.3 Review dependency vulnerabilities and remove unused dependencies.
- [ ] 14.4 Run formatting, linting, type checking, unit tests, integration tests, and end-to-end tests.
- [ ] 14.5 Review concurrency, race conditions, deterministic tie-breaking, and unsafe movement edge cases.
- [ ] 14.6 Review failure handling, observability, and recovery paths.
- [ ] 14.7 Verify documentation against actual commands and current implementation.
- [ ] 14.8 Create a reproducible demo scenario that clearly shows normal coordination, a conflict negotiation, a blocked-aisle reroute, and a robot/network failure recovery.
- [ ] 14.9 Prepare a final architecture diagram, feature summary, benchmark results, known limitations, and demo instructions.
- [ ] 14.10 Perform a final repository review and confirm every roadmap item is either complete or explicitly marked as not implemented/out of scope with rationale.

**Exit criteria:** The product is demonstrable, reproducible, tested, documented, and its claims are backed by actual evidence.

---

## Definition of complete product

EdgeFleet is considered complete when:

1. All in-scope roadmap checkboxes are checked with evidence, or any excluded item has an explicit documented rationale accepted by the team.
2. Multiple independent robot agents navigate and coordinate in the warehouse simulator.
3. Robot-to-robot coordination is peer-to-peer; the dashboard/backend are not the central movement decision-maker.
4. Path planning, conflict negotiation, deadlock handling, dynamic task allocation, and fault recovery work in tested scenarios.
5. Edge predictions, if retained, have measurable evaluation results and safe fallbacks.
6. The monitoring dashboard exposes live robot/task/conflict state and benchmark metrics.
7. The Stop-and-Wait comparison is reproducible and reports actual results, including whether the SIH targets were achieved.
8. A clean setup can launch and run the documented end-to-end demonstration.

## Task completion report template

Use this format after each implementation task:

```text
Task:
Gravitas skill loaded:
Scope followed:
Files changed:
Implementation summary:
Commands executed:
Tests/checks and observed results:
Roadmap checkboxes changed:
Known gaps / risks:
Commit and push status (if applicable):
```

