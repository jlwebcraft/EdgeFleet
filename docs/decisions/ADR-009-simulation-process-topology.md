# ADR-009: Simulation Process Topology

- **ADR Number:** ADR-009
- **Title:** Simulation Process Topology
- **Status:** Accepted
- **Date:** 2026-12-13

---

## 1. Context

EdgeFleet supports headless deterministic simulation, multi-seed benchmarking across `3–4`, `10`, and `25+` robots, and eventual networked P2P execution ([ROADMAP.md](../../ROADMAP.md) Section 0 & Phases 2–5, 12; [ARCHITECTURE.md](../ARCHITECTURE.md) Section 9). Selecting how logical Robot Agents and the Simulation Engine map onto OS processes affects determinism, test speed, debugging, memory isolation, and future distributed deployment.

## 2. Problem Statement

Should the initial EdgeFleet MVP execute all logical Robot Agents inside a single Python process or launch a separate OS process per robot agent?

## 3. Decision Drivers

- **Deterministic execution (`ADR-001`, `ADR-004`):** Exact tick-synchronized reproducibility without OS scheduling races.
- **Testing & benchmark throughput:** Running `25+` robots across multi-seed Stop-and-Wait vs. EdgeFleet suites rapidly in CI.
- **Logical isolation:** Preventing agents from accidentally sharing mutable state or bypassing P2P messaging (`ARCHITECTURE.md` Section 5.4).
- **Clean migration path:** Ability to move agents to independent OS processes or containers over QUIC (`ADR-006`) without rewriting coordination logic.

## 4. Alternatives Considered

### Option A: Single-Process Logical Agent Isolation
- **Summary:** The Simulation Engine and all $N$ logical `RobotAgent` instances execute within one Python process, stepped deterministically by the tick scheduler (`ADR-004`). Agents hold strictly private state objects and exchange peer messages solely through the `P2PTransport` abstraction (`SimulatedP2PTransport`).
- **Pros:** Bit-for-bit deterministic tick execution; zero IPC serialization/socket race conditions during simulation; easy single-debugger breakpoints across agents; negligible process startup overhead for `25+` robots in CI.
- **Cons:** Requires discipline and isolation tests so agents do not share mutable references or call Simulation internals as a central planner.

### Option B: Separate OS Process per Robot Agent (Multi-Process)
- **Summary:** Each robot spawns as an independent OS process communicating with peers and the simulator over sockets/pipes.
- **Pros:** Enforces OS-level memory isolation automatically and mirrors physical multi-robot deployment directly.
- **Cons:** Introduces IPC synchronization complexity to maintain strict tick determinism (`ADR-001`), high OS resource/startup overhead at `25+` robots, and fragile cross-process debugging on Windows/CI.

## 5. Decision

Adopt **Single-Process Logical Agent Isolation** for the EdgeFleet MVP simulation, coupled with **strict memory-isolation boundaries and transport-abstracted P2P messaging**.

- Every robot is instantiated as an independent `RobotAgent` object owning private local state, private `GridMap` belief, private `PathPlanner`, private `ReservationTable`, and its own `P2PTransport` endpoint (`SimulatedP2PTransport`).
- **Anti-Centralization Guardrail:** Sharing an OS process must **never** turn the `SimulationEngine` into a centralized fleet planner. `SimulationEngine` holds no references to agent planners, reservation tables, or task bidders—it delivers frozen world observations and collects `ProposedAction` values solely through the public step interface (`ARCHITECTURE.md` Section 2.A).

### Migration Path to Distributed Runtime
Because `RobotAgent` logic depends only on:
1. An observation/action interface (`WorldAdapter`), and
2. The abstract `P2PTransport` + `MessageCodec` interfaces (`ADR-006`, `ADR-007`),

a future distributed runtime can wrap each `RobotAgent` in its own OS process or Docker container communicating over `QuicP2PTransport` (`aioquic`) and remote simulation RPC/ROS 2 bridges without changing path planning, conflict negotiation, or task allocation algorithms.

## 6. Detailed Rationale

Single-process logical isolation directly enables deterministic fixed-step simulation (`ADR-001`, `ADR-004`) and fast multi-seed benchmarking (`ADR-010`) at `25+` robots on standard developer laptops and CI runners, while enforcing architectural decentralization via strict object boundaries and unit tests (`ROADMAP.md` 3.7: "Add tests proving that agents maintain separate local state and can operate independently").

## 7. Positive Consequences

- Fast test suite execution and effortless single-process step debugging.
- Zero OS-scheduler flakiness in CI or Stop-and-Wait vs. EdgeFleet benchmarks.
- Clean 1:1 migration path to multi-process QUIC agents when hardware or distributed demos require it.

## 8. Negative Consequences

- Memory isolation between agents relies on interface discipline and automated tests rather than OS process boundaries in the MVP.

## 9. Risks and Mitigations

| Risk | Mitigation |
|------|------------|
| Mutable object reference accidentally shared between two agents (e.g., shared `GridMap` instance) | Pass deep-copied/immutable snapshots across boundaries; enforce via Phase 3 isolation unit tests (`ROADMAP.md` 3.7) |
| Developer shortcuts P2P by reading sibling agent attributes directly | Enforce strict `P2PTransport` peer-cache interaction and verify with static/unit checks where agents live in isolated contexts |

## 10. Implementation Implications

- Implement `RobotAgent` (`Phase 3`) with zero references to sibling `RobotAgent` instances.
- All peer knowledge enters `RobotAgent` solely via `P2PTransport` callbacks/inboxes (`Phase 5`).

## 11. Verification Strategy

- Phase 3 isolation tests (`3.7`): instantiate `>= 3` agents, mutate one agent's local obstacle map/state, and assert sibling agents' local maps and state remain unchanged unless communicated over `P2PTransport`.

## 12. References

- [ROADMAP.md](../../ROADMAP.md) — Items 3.1, 3.6, 3.7, 5.3
- [PRODUCT_SPEC.md](../PRODUCT_SPEC.md) — `FR-006`, `FR-007`, `FR-010`, `FR-016`
- [ARCHITECTURE.md](../ARCHITECTURE.md) — Sections 5.4, 9

## 13. Related ADRs

- [ADR-001](ADR-001-simulation-execution-model.md) (Simulation Execution Model)
- [ADR-004](ADR-004-simulation-time-and-scheduling.md) (Simulation Time and Tick Scheduling)
- [ADR-006](ADR-006-p2p-transport.md) (P2P Transport Selection)
