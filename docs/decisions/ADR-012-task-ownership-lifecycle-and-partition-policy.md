# ADR-012: Task Ownership Lifecycle and Partition Policy

- **ADR Number:** ADR-012
- **Title:** Task Ownership Lifecycle and Partition Policy
- **Status:** Superseded by [ADR-013](ADR-013-exclusive-task-ownership-and-lease-protocol.md)
- **Date:** 2026-12-13

> **Superseded Notice (2026-12-13):** This ADR is superseded by [ADR-013: Exclusive Task Ownership and Lease Protocol](ADR-013-exclusive-task-ownership-and-lease-protocol.md), which replaces the passive `C`-tick confirmation option with a formal `(task_id, ownership_epoch)` invariant, single-vote fixed-membership unanimous acknowledgement, explicit simulation-vs-wall-clock lease timing and restart rules, and 10 audited adversarial scenarios.

---

## 1. Context

[ADR-008](ADR-008-decentralized-task-allocation.md) selected a decentralized Peer Bid-and-Claim auction protocol with a conservative pause during partitions. A technical audit of `ADR-008` identified that its high-level description lacked formal ownership lifecycle state transitions, explicit confirmation evidence rules, a distinction between provisional vs. confirmed vs. executed ownership, and exact scoping of `FR-028` duplicate-ownership guarantees under arbitrary network partitions.

This ADR supersedes [ADR-008](ADR-008-decentralized-task-allocation.md) to define rigorous, non-centralized task ownership semantics aligned with `FR-028`, `FR-029`, `FR-037`, and `FR-038`.

## 2. Problem Statement

What exact task ownership states, confirmation rules, lease expiry semantics, and conservative partition policies govern EdgeFleet's decentralized Bid-and-Claim protocol, and what are the exact boundaries of its duplicate-ownership guarantees?

## 3. Decision Drivers

- **Zero central allocator:** All state transitions and conflict resolution occur via peer P2P coordination (`ARCHITECTURE.md` Section 2.F).
- **Prevent premature execution:** A robot must not begin moving to execute a task while its claim is only provisional.
- **Honest distributed-systems guarantees:** Never claim both arbitrary partition tolerance and unconditional exclusive ownership without consensus quorums.
- **Safe local autonomy (`FR-037`):** Partitioned robots must still preserve local collision avoidance and safe stopping regardless of task-claim pauses.

## 4. Alternatives Considered

### Option A: Single-Step Optimistic Claim & Immediate Execution
- **Summary:** Winner begins moving immediately when local `W`-tick bid timer expires.
- **Pros:** Saves `1–2` ticks on claim.
- **Cons:** High risk of dual execution if a delayed bid or abrupt network partition occurs right before confirmation.

### Option B: Full Majority-Quorum Consensus (Raft/Paxos) per Task
- **Summary:** Require strict majority (`> N/2`) replicated log commit for every task assignment.
- **Pros:** Strong linearizability across minority partitions.
- **Cons:** Introduces leader election and stalls all allocation whenever `< N/2 + 1` peers are reachable; excessive complexity for MVP.

### Option C: Lease-Backed Bid-and-Claim with Confirmation Guard & Conservative Partition Hold
- **Summary:** Explicit 8-state ownership lifecycle prohibiting execution during provisional claims, requiring verified connected peer membership + lease-backed confirmation guard (peer ACKs or uncontested confirmation window with zero missing-heartbeat peers), and pausing new task claims whenever peer connectivity cannot be verified.
- **Pros:** Eliminates duplicate execution in connected and single-crash scenarios without a central allocator or Raft complexity; explicitly honest about partition trade-offs.
- **Cons:** Adds `C`-tick confirmation latency (`~2` ticks) and pauses new task acquisition across partitioned sub-fleets until reconnection.

## 5. Decision

Supersede [ADR-008](ADR-008-decentralized-task-allocation.md) and adopt **Lease-Backed Bid-and-Claim with Explicit Ownership Lifecycle and Conservative Partition Hold**:

### 5.1 Formal Task Ownership Lifecycle States

1. **`TASK_ADVERTISED` (`created`):** Unallocated task is visible in the shared environment.
2. **`BID_SUBMITTED`:** Eligible agents broadcast `TaskBid(task_id, robot_id, bid_score, bid_tick, seq)`.
3. **`BID_WINDOW_CLOSED`:** After `W` ticks, each agent deterministically ranks received bids by `(priority_match, lowest_bid_score, ascending robot_id)`.
4. **`CLAIM_PROPOSED` (Provisional Only):** Top-ranked agent broadcasts `TaskClaimPropose(task_id, robot_id, bid_score, propose_tick, lease_ttl, seq)` and enters provisional wait. **The agent MUST NOT begin executing or moving toward pickup in this state.**
5. **`CLAIM_CONFIRMED`:** Authoritative ownership established once confirmation conditions hold (Section 5.2); agent broadcasts `TaskClaimConfirm(..., claim_lease_ttl, seq)`.
6. **`TASK_ACTIVE` (`in_progress`):** Confirmed owner navigates to pickup/drop-off while refreshing its lightweight lease inside periodic P2P state heartbeats (`ADR-007`).
7. **`TASK_COMPLETED`:** Terminal completion recorded; ownership closes cleanly.
8. **`CLAIM_EXPIRED_OR_RELEASED`:** Triggered when `claim_lease_ttl` expires, owner emits failure/`no_path`, or deterministic reconciliation requires yielding; task returns to `TASK_ADVERTISED` (`FR-029`, `FR-038`).

### 5.2 Distinction Between Duplicate States

- **Duplicate Provisional Claims:** Two agents enter `CLAIM_PROPOSED` concurrently (e.g., due to delayed bids). Harmless contention; resolved deterministically before execution begins.
- **Duplicate Confirmed Ownership:** Two agents both transition to `CLAIM_CONFIRMED` for the same `task_id` (possible only across an abrupt partition race before heartbeat timeouts trigger).
- **Duplicate Task Execution:** Two agents physically move to pick up/serve the same `task_id` simultaneously. Prevented in connected and single-robot-crash modes by prohibiting execution during `CLAIM_PROPOSED`, and avoided during detected partitions by pausing new claims.

### 5.3 Answers to Core Protocol Audit Questions

1. **When a claim becomes authoritative:** Upon transitioning to `CLAIM_CONFIRMED`, after `BID_WINDOW_CLOSED`, `CLAIM_PROPOSED` confirmation window `C` ticks elapses with zero higher-priority objections AND verified healthy peer membership.
2. **Evidence required before treating self as owner:** (a) Peer health monitor shows connected peer membership (`no unexplained peer heartbeat timeouts` in the active fleet view), (b) `W`-tick bid window closed with self ranked #1, and (c) either explicit `TaskClaimAck` from all verified active peers OR `C`-tick confirmation guard window (`C >= 2 * max_nominal_msg_delay_ticks`) completed with zero conflicting higher-priority proposals. (Chosen for MVP: **Verified-Membership Confirmation Guard + Lease**—avoids heavy consensus quorums while preventing blind self-confirmation).
3. **Executing while provisional:** **Strictly forbidden.** No robot may move toward pickup or mark `TASK_ACTIVE` while in `CLAIM_PROPOSED`.
4. **Two robots simultaneously believe they won:** Resolved deterministically via `(earliest_confirm_tick, lowest_bid_score, ascending robot_id)`; the losing agent aborts immediately if still provisional or releases its claim cleanly upon receiving the winning `TaskClaimConfirm`.
5. **Partition before claim confirmation:** Heartbeat monitor flags unverified peer membership; agent aborts `CLAIM_PROPOSED`, refuses transition to `CLAIM_CONFIRMED`, and enters conservative hold on new claims.
6. **Partition immediately after confirmation:** Already-confirmed `TASK_ACTIVE` agent retains its local safety controls and may complete/hold safely; remaining disconnected peers pause new task claims while connectivity is unverified. (Exception: if `N - 1` mutually connected peers unambiguously verify a single robot's crash/offline fault vs. a multi-node network split—e.g., simulator unit-fault event or confirmed `failed` status—they reassign that unit's task after `claim_lease_ttl` expires).
7. **Can two disconnected agents independently reclaim the same task?** Under an arbitrary partition *without* conservative hold, yes; under this **Conservative Partition Hold**, agents with unverified peer membership **do not** initiate new bids or confirmations, preventing independent re-claiming across split sub-fleets (trading new-task availability for ownership safety).
8. **Expired or stale claims:** Every claim carries `claim_lease_ttl` and monotonic `sequence`; unrefreshed leases expire at `expires_at_tick`, returning the task to `TASK_ADVERTISED`, and stale lower-sequence claims are dropped (`FR-038`).
9. **Reconciling competing ownership records:** Upon partition heal, peers exchange active ownership state; deterministic precedence `(active_execution_over_confirmed, earliest_confirm_tick, lowest_bid_score, ascending robot_id)` selects one canonical owner, and any duplicate claimant releases/aborts cleanly (logging an explicit conflict-recovery event if physical pickup had already started).

### 5.4 Narrowed `FR-028` Guarantee Scope

Because no central lock or majority-quorum Raft log is used, **absolute zero-duplicate confirmed ownership across arbitrary simultaneous partition-and-confirm races cannot be guaranteed mathematically**. Instead, EdgeFleet guarantees:
- **Zero duplicate execution** across connected fleets and single-robot crash scenarios (`FR-028`, `FR-029`).
- **Conservative prevention of new split-brain claims** once network partitions are detected via heartbeat timeouts (`FR-037`).
- **Deterministic reconciliation** if an abrupt race occurred prior to partition detection.

## 6. Detailed Rationale

Adding explicit `CLAIM_PROPOSED` vs. `CLAIM_CONFIRMED` states, prohibiting provisional execution, and requiring verified connected peer membership before confirming new claims closes the safety gap in `ADR-008` without adding a central allocator or Raft quorum overhead. Explicitly narrowing `FR-028`'s scope keeps requirements honest and verifiable.

## 7. Positive Consequences

- Eliminates premature dual execution from delayed `TaskBid` packets.
- Clear, testable 8-state machine for Phase 7 (`7.1`–`7.8`).
- Honest, explicit CAP/FLP boundary aligned with `PRODUCT_SPEC.md` `FR-028`, `FR-029`, `FR-037`, `FR-038`.

## 8. Negative Consequences

- `W + C` ticks total allocation latency (`~4` ticks) before pickup motion begins.
- A partitioned sub-fleet pauses accepting **new** tasks until connectivity is restored or fault isolation confirms a single crashed unit.

## 9. Risks and Mitigations

| Risk | Mitigation |
|------|------------|
| `claim_lease_ttl` too short causes false expiration under transient jitter | Set `claim_lease_ttl` comfortably above nominal heartbeat period + jitter budget and refresh via periodic P2P heartbeats |
| Split fleet stalls new task throughput during long partition | Explicitly documented safety-over-availability trade-off (`Section 5.4`); local safety and in-flight navigation remain active |

## 10. Implementation Implications

- Implement the 8-state ownership machine and `TaskClaimLease` inside Phase 7 (`7.2`–`7.6`).
- Update `PRODUCT_SPEC.md` `FR-028` to reflect the narrowed, honest partition guarantee boundary.

## 11. Verification Strategy

- Phase 7 tests (`7.8`): verify zero execution in `CLAIM_PROPOSED`, deterministic tie-break on simultaneous proposals, lease expiry reassignment on owner crash, conservative pause on new claims during simulated partition, and deterministic reconciliation upon partition heal.

## 12. References

- [ADR-008](ADR-008-decentralized-task-allocation.md) (Superseded)
- [ROADMAP.md](../../ROADMAP.md) — Phase 7 (`7.1`–`7.8`) & `9.4`
- [PRODUCT_SPEC.md](../PRODUCT_SPEC.md) — `FR-026`–`FR-030`, `FR-037`, `FR-038`
- [ARCHITECTURE.md](../ARCHITECTURE.md) — Sections 2.F, 7 (Flows 4 & 8), 8

## 13. Related ADRs

- [ADR-004](ADR-004-simulation-time-and-scheduling.md) (Simulation Time and Tick Scheduling)
- [ADR-006](ADR-006-p2p-transport.md) (P2P Transport Selection)
- [ADR-007](ADR-007-message-serialization.md) (Message Serialization)
- [ADR-008](ADR-008-decentralized-task-allocation.md) (Superseded Decentralized Task Allocation)
