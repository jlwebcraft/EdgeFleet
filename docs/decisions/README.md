# Architecture Decision Records (ADRs)

This directory contains EdgeFleet's Architecture Decision Records (ADRs), established under [ROADMAP.md](../../ROADMAP.md) item **1.7**.

## ADR Process

1. **Template:** Every new ADR must follow [000-template.md](000-template.md) and include all 17 required sections (ADR number, title, status, date, context, problem statement, decision drivers, alternatives considered, decision, detailed rationale, positive/negative consequences, risks & mitigations, implementation implications, verification strategy, references, and related ADRs).
2. **Naming:** Name files `ADR-NNN-short-kebab-title.md` with sequential three-digit numbering (`ADR-001`, `ADR-002`, ...).
3. **Statuses:** Use only `Proposed`, `Accepted`, `Deprecated`, or `Superseded`. Mark `Accepted` only after an actual decision and rationale are recorded.
4. **Immutability & Amendments:**
   - **Material decision changes:** Once `Accepted`, do not silently rewrite history—create a new sequential ADR marked `Accepted` and update the prior record's status to `Superseded` (linking to its replacement).
   - **Editorial / non-material clarifications:** Factual corrections, reference clarifications, or precision refinements that preserve the accepted core decision may be appended in a dated `## Audit Amendment` section (preserving the original text transparently) and noted in the ADR Register.
5. **Register:** Update the ADR Register below whenever an ADR is created, amended, or changes status.

---

## ADR Register

| ADR | Decision | Status | Date |
|-----|----------|--------|------|
| [ADR-001](ADR-001-simulation-execution-model.md) | Simulation Execution Model (Fixed-Step Discrete-Time) | Accepted | 2026-12-13 |
| [ADR-002](ADR-002-grid-coordinates-and-movement.md) | Grid Coordinates and Movement (Top-Left `(x, y)`, 4-Connected, Manhattan) | Accepted | 2026-12-13 |
| [ADR-003](ADR-003-robot-footprint-and-collision.md) | Robot Footprint and Collision Semantics (`1x1` Cell & Edge-Swap Invariants) | Accepted | 2026-12-13 |
| [ADR-004](ADR-004-simulation-time-and-scheduling.md) | Simulation Time and Tick Scheduling (Logical Clock & Frozen Snapshots) | Accepted | 2026-12-13 |
| [ADR-005](ADR-005-reservation-strategy.md) | Reservation Strategy (Rolling-Horizon `(x, y, tick)` Windows) | Superseded by [ADR-011](ADR-011-vertex-and-edge-reservation-semantics.md) | 2026-12-13 |
| [ADR-006](ADR-006-p2p-transport.md) | P2P Transport Selection (QUIC / `aioquic` behind `P2PTransport`; Amended 2026-12-13) | Accepted | 2026-12-13 |
| [ADR-007](ADR-007-message-serialization.md) | Message Serialization (UTF-8 JSON behind `MessageCodec` with Validation) | Accepted | 2026-12-13 |
| [ADR-008](ADR-008-decentralized-task-allocation.md) | Decentralized Task Allocation (Peer Bid-and-Claim + Partition Pause) | Superseded by [ADR-012](ADR-012-task-ownership-lifecycle-and-partition-policy.md) | 2026-12-13 |
| [ADR-009](ADR-009-simulation-process-topology.md) | Simulation Process Topology (Single-Process Logical Isolation) | Accepted | 2026-12-13 |
| [ADR-010](ADR-010-benchmark-methodology.md) | Benchmark Methodology (Paired Multi-Seed Stop-and-Wait vs. EdgeFleet; Amended 2026-12-13) | Accepted | 2026-12-13 |
| [ADR-011](ADR-011-vertex-and-edge-reservation-semantics.md) | Vertex and Edge Reservation Semantics (Dual `(cell, tick)` + Undirected Edge Keys) | Accepted | 2026-12-13 |
| [ADR-012](ADR-012-task-ownership-lifecycle-and-partition-policy.md) | Task Ownership Lifecycle and Partition Policy (8-State Machine & Conservative Hold) | Superseded by [ADR-013](ADR-013-exclusive-task-ownership-and-lease-protocol.md) | 2026-12-13 |
| [ADR-013](ADR-013-exclusive-task-ownership-and-lease-protocol.md) | Exclusive Task Ownership and Lease Protocol (Single-Vote Unanimous ACK + Epoch Leases) | Superseded by [ADR-014](ADR-014-fixed-membership-majority-quorum-ownership.md) | 2026-12-13 |
| [ADR-014](ADR-014-fixed-membership-majority-quorum-ownership.md) | Fixed-Membership Majority Quorum Task Ownership (`Q = floor(N/2)+1`, Epoch Leases; Amended 2026-12-13: Epoch Fencing) | Accepted | 2026-12-13 |
