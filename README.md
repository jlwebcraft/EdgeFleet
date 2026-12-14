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

## Python Development Setup & Quality Checks

EdgeFleet uses `pyproject.toml` as the canonical Python (`>=3.11,<3.14`) project configuration and `requirements.lock` (generated via `pip-compile`) for exact reproducible dependency locking.

### Environment Setup (Windows PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.lock
.\.venv\Scripts\python.exe -m pip install --no-deps -e .
```

To regenerate `requirements.lock` after updating `pyproject.toml` (requires `pip-tools` in the active environment):

```powershell
pip-compile --extra=dev --output-file=requirements.lock pyproject.toml
```

### Configuration & Environment Variables

EdgeFleet uses [edgefleet.config](src/edgefleet/config.py) (`EdgeFleetSettings` + `load_settings()`) backed by Pydantic v2 validation (`frozen=True`, `extra="forbid"`, `hide_input_in_errors=True`):

- **`.env.example`** (safe to commit): Documents non-secret local defaults. Copy it to `.env` for local overrides (`Copy-Item .env.example .env`).
- **`.env`** (local-only, gitignored via `.gitignore`): Optional `KEY=VALUE` file loaded by `load_settings()`; explicit process environment variables always take precedence over `.env`. Never commit `.env` or real credentials—supply production secrets through a secure runtime environment or secret manager.
- **Currently supported variables:**
  - `EDGEFLEET_ENV` (default: `development`; allowed: `development`, `test`, `staging`, `production`)
  - `EDGEFLEET_LOG_LEVEL` (default: `INFO`; allowed: `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL`)
- Additional settings for future components (API, MQTT, PostgreSQL, QUIC) will be introduced in their respective milestones.

### Verification Commands

Run all quality checks using the isolated `.venv` Python interpreter so globally installed tools are never invoked accidentally:

- **Formatting check:** `.\.venv\Scripts\python.exe -m ruff format --check .`
- **Linting:** `.\.venv\Scripts\python.exe -m ruff check .`
- **Type checking:** `.\.venv\Scripts\python.exe -m mypy src tests`
- **Tests (all packaging & config tests):** `.\.venv\Scripts\python.exe -m pytest -ra`
- **Dependency integrity:** `.\.venv\Scripts\python.exe -m pip check`

### Bootstrap Simulator CLI (Phase 2)

A deterministic Phase 2 bootstrap runner, CLI (`edgefleet` / `python -m edgefleet`), and 2D SVG visualizer exercise map validation, seeded scenario generation, runtime world initialization, clock progression, and state rendering without autonomous agent movement or task allocation yet (Phases 3–7). See [docs/RUNNER_CLI.md](docs/RUNNER_CLI.md) and [docs/VISUALIZATION.md](docs/VISUALIZATION.md) for commands, flags, SVG/JSON output, and limitations.

```powershell
.\.venv\Scripts\edgefleet.exe validate-map --map examples/maps/warehouse_5x4.json
.\.venv\Scripts\edgefleet.exe run --map examples/maps/warehouse_5x4.json --scenario-id demo-warehouse --seed 42 --robots 3 --tasks 4 --ticks 10
.\.venv\Scripts\edgefleet.exe render --map examples/maps/warehouse_5x4.json --output $env:TEMP\warehouse.svg --scenario-id demo-visual --seed 42 --robots 3 --tasks 4
```

### Continuous Integration

EdgeFleet uses [EdgeFleet CI](.github/workflows/ci.yml) on GitHub Actions to verify that every push to `main` and pull request targeting `main` (plus manual `workflow_dispatch` runs) preserves dependency reproducibility and passes all quality gates across the supported compatibility matrix before merge:

- **Matrix:** `ubuntu-latest` and `windows-latest` across Python `3.11`, `3.12`, and `3.13` (`fail-fast: false`).
- **Checks:** Installs pinned dependencies from `requirements.lock`, installs `edgefleet` (`--no-deps -e .`), verifies `pip check`, and runs `ruff format --check .`, `ruff check .`, `mypy src tests`, and `pytest -ra`.

> **Note:** Only packaging and configuration foundation checks exist at this stage. The verified Phase 1 clean-clone setup record is documented in [docs/SETUP_VERIFICATION.md](docs/SETUP_VERIFICATION.md).

---

## Development Process & Roadmap

This repository follows a strict, milestone-based engineering process governed by [ROADMAP.md](ROADMAP.md):

- Checkboxes in `ROADMAP.md` are marked complete (`[x]`) only after implementation, acceptance checks, and verification evidence are observed.
- Material architectural choices must be documented as ADRs in `docs/decisions/` before committing to them.
- Development follows the project's **Gravitas** engineering workflow (reconnaissance before editing, scoped changes, proportional planning, and evidence-backed verification).

See [ROADMAP.md](ROADMAP.md) for the full 14-phase roadmap and current progress.
