# EdgeFleet

**Edge-AI Based Distributed Fleet Coordination for Autonomous Mobile Robots (AMRs) in Smart Warehouses**

> **Development Status:** Early initialization — **Phase 1 (Repository foundation and project specifications)**. Only initial repository documentation and roadmap tracking exist at this stage; the simulator, robot agents, backend, dashboard, and ML components are **planned** and have **not** been implemented yet.

---

## Smart India Hackathon (SIH) 2026 Details

| Field | Details |
|-------|---------|
| **Hackathon** | Smart India Hackathon 2026 |
| **Problem Statement ID** | SIH26123 |
| **Theme / Category** | Smart Automation · Software |
| **Team Name** | ALPHACODERS_LJIET |
| **Team ID** | 165693 |

---

## Project Objective

EdgeFleet aims to build a software-first, reproducible warehouse simulation and decentralized fleet-coordination platform in which multiple autonomous mobile robot (AMR) agents make local decisions and coordinate directly with peers.

By design, backend persistence and monitoring interfaces serve strictly as observability and supporting layers—they must not act as a central decision-maker for robot movement or peer conflict resolution.

### Evaluation Targets (Planned)

As defined in [ROADMAP.md](ROADMAP.md), the system will be evaluated against the following project targets once implemented (these are targets to measure honestly, not pre-claimed outcomes):

- **Zero inter-robot collisions** across the defined simulation evaluation suite.
- **At least 20% reduction in total task completion time** compared to a Stop-and-Wait baseline under identical maps, tasks, robot counts, and seeds.
- **Graceful fault tolerance** during temporary communication loss, dynamic obstacles, task changes, and robot failures.
- **Scalability evaluation** starting with 3–4 robots and progressing to 10 and 25+ robots where practical.

---

## Key Capabilities (Planned)

The capabilities below are planned across the milestones in [ROADMAP.md](ROADMAP.md) and are not yet implemented:

- **Deterministic Warehouse Simulation:** Custom Python grid simulator with fixed-seed reproducibility and separation between simulation time and wall-clock time.
- **Autonomous Robot Agents:** Independent agents maintaining local perception, state versioning, lifecycle transitions, and local decision cycles without a central planner.
- **Grid Path Planning:** Reusable occupancy-grid navigation using Dijkstra and A* with route validation and dynamic replanning.
- **Direct Peer-to-Peer Coordination:** Decentralized robot-to-robot state and intent exchange with explicit message schemas, freshness checks, and resilience to simulated network faults.
- **Conflict & Deadlock Resolution:** Time-window reservations, deterministic right-of-way/tie-breaking, peer negotiation, and decentralized deadlock detection and recovery.
- **Dynamic Task Allocation:** Decentralized peer task announcement, claiming/bidding, deterministic ownership resolution, and reassignment on failures or priority changes.
- **Edge Intelligence:** Local predictive models (e.g., ETA, congestion, battery, task duration) evaluated against non-ML baselines with mandatory safe fallbacks.
- **Observability & Monitoring Dashboard:** Read-oriented FastAPI services, MQTT monitoring telemetry, PostgreSQL persistence, and a Next.js fleet monitoring dashboard.

---

## Proposed Technology Stack

The following stack reflects the intended technical direction in [ROADMAP.md](ROADMAP.md). Open choices (such as P2P transport selection between QUIC and WebRTC) will be evaluated and recorded in Architecture Decision Records before implementation.

| Layer | Proposed Technology | Notes |
|-------|---------------------|-------|
| **Core Simulation, Agents, Algorithms & ML** | Python | Custom deterministic Python grid simulator (ROS 2 / Gazebo is optional future work) |
| **Path Planning** | A* and Dijkstra | Occupancy-grid representation |
| **Edge / Local Prediction** | scikit-learn, XGBoost | Used only where measurable improvement over non-ML baselines is demonstrated |
| **Robot-to-Robot Coordination** | Direct P2P messaging | Evaluate QUIC vs WebRTC and record decision in `docs/decisions/` |
| **Telemetry / Monitoring Transport** | MQTT | Monitoring/observability only; not the robot coordination control plane |
| **Backend API** | FastAPI | Configuration, run management, and read-oriented monitoring APIs |
| **Persistent Storage** | PostgreSQL | Scenarios, runs, snapshots/events, tasks, metrics, and evaluation metadata |
| **Real-Time Cache / State Support** | Redis | Included only where clearly justified |
| **Monitoring Dashboard** | Next.js, TypeScript, Tailwind CSS | Observer/management UI only |
| **Packaging & Deployment** | Docker, Docker Compose | Containerized local development and demonstration setup |

---

## High-Level Architecture Overview (Planned)

EdgeFleet separates **decentralized robot coordination** from **observability and persistence**:

1. **Decentralized Coordination Plane (Simulation & Robot Agents):**
   - Each robot agent executes its own perception, path planning, reservation, conflict negotiation, task claiming, and optional edge inference locally.
   - Peers exchange state and movement intents directly over the P2P abstraction rather than delegating movement decisions to a central server.
   - Simulation collision safety is enforced independently of ML predictions.

2. **Observability & Supporting Plane (Backend, Telemetry & Dashboard):**
   - Agents/simulation emit monitoring telemetry over MQTT.
   - FastAPI, PostgreSQL, and (where justified) Redis manage scenario configuration, run tracking, and read-oriented historical/live observability APIs.
   - The Next.js dashboard visualizes maps, routes, reservations, alerts, and baseline-vs-EdgeFleet metrics without controlling robot movement.

---

## Documentation Structure

- [ROADMAP.md](ROADMAP.md) — Single source of truth for project scope, engineering rules, milestone checklists, and completion criteria.
- [docs/README.md](docs/README.md) — Documentation index and planned specification documents.
- [docs/decisions/](docs/decisions/) — Reserved location for Architecture Decision Records (ADRs).

---

## Development Process & Roadmap

This repository follows a strict, milestone-based engineering process governed by [ROADMAP.md](ROADMAP.md):

- Checkboxes in `ROADMAP.md` are marked complete (`[x]`) only after implementation, acceptance checks, and verification evidence are observed.
- Material architectural choices must be documented as ADRs in `docs/decisions/` before committing to them.
- Development follows the project's **Gravitas** engineering workflow (reconnaissance before editing, scoped changes, proportional planning, and evidence-backed verification).

See [ROADMAP.md](ROADMAP.md) for the full 14-phase roadmap and current progress.
