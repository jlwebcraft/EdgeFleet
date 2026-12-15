# EdgeFleet Documentation

This directory holds EdgeFleet project specifications, architectural documentation, evaluation reports, and Architecture Decision Records (ADRs).

> **Note:** This index lists the currently available EdgeFleet project documentation. Authoritative implementation progress and milestone completion status are maintained in [ROADMAP.md](../ROADMAP.md); documents marked as `Planned (not yet created)` have not yet been created and will be authored in their designated roadmap tasks.

## Documentation Map

| Path | Purpose | Status | Roadmap Reference |
|------|---------|--------|-------------------|
| [../README.md](../README.md) | Project overview, SIH26123 context, stack, and status | Present | 1.4 |
| [../ROADMAP.md](../ROADMAP.md) | Single source of truth for requirements and milestone progress | Present | 1.4 |
| [decisions/](decisions/) | Architecture Decision Records (ADRs) register, [template](decisions/000-template.md), and `ADR-001`–`ADR-014` | Present | 1.7 |
| [PRODUCT_SPEC.md](PRODUCT_SPEC.md) | Product requirements and MVP scope | Present | 1.5 |
| [ARCHITECTURE.md](ARCHITECTURE.md) | High-level architecture, trust boundaries, and data flows | Present | 1.6 |
| [SETUP_VERIFICATION.md](SETUP_VERIFICATION.md) | Clean-clone setup verification log and command results | Present | 1.11 |
| [DOMAIN_MODEL.md](DOMAIN_MODEL.md) | Typed domain models, validation invariants, and ADR alignment | Present | 2.1–2.2 |
| [MAP_FORMAT.md](MAP_FORMAT.md) | Versioned JSON warehouse map format and loader error contract | Present | 2.3 |
| [SCENARIO_GENERATION.md](SCENARIO_GENERATION.md) | Reproducible warehouse scenario model, config, and seeded generator | Present | 2.4 |
| [SIMULATION_ENGINE.md](SIMULATION_ENGINE.md) | SimulationClock, event queue, and six-stage execution loop | Present | 2.5 |
| [ROBOT_RUNTIME_STATE.md](ROBOT_RUNTIME_STATE.md) | Robot runtime initialization, immutable world snapshot, and atomic updates | Present | 2.6 |
| [TASK_LIFECYCLE.md](TASK_LIFECYCLE.md) | Task lifecycle transition table, cross-entity consistency, and Stage 6 events | Present | 2.7 |
| [RUNNER_CLI.md](RUNNER_CLI.md) | Phase 2 bootstrap scenario runner, CLI flags, JSON schema, and limitations | Present | 2.8 |
| [TESTING.md](TESTING.md) | Phase 2 test organization, regression coverage, determinism tests, and CI matrix | Present | 2.9 |
| [VISUALIZATION.md](VISUALIZATION.md) | 2D SVG warehouse visualizer, runtime overlays, and `edgefleet render` CLI | Present | 2.10 |
| [ROBOT_AGENTS.md](ROBOT_AGENTS.md) | Independent `RobotAgent` abstraction, local state ownership, and `AgentDecisionPolicy` | Present | 3.1 |
| [LOCAL_PERCEPTION.md](LOCAL_PERCEPTION.md) | Agent-local Manhattan perception, occupancy views, and world snapshot layout | Present | 3.2 |
| [LOCAL_INTENT.md](LOCAL_INTENT.md) | Agent-owned `LocalIntent` model, validation invariants, and policy integration | Present | 3.3 |
| [LOCAL_STATE_SNAPSHOTS.md](LOCAL_STATE_SNAPSHOTS.md) | Versioned `LocalStateSnapshot`, `PeerStateCache`, and freshness rules | Present | 3.4 |
| `EVALUATION.md` | Experimental setup, benchmark results, and reproducibility | Planned (not yet created) | 12.12 |
