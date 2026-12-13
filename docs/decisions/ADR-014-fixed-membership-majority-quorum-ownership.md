# ADR-014: Fixed-Membership Majority Quorum Task Ownership

- **ADR Number:** ADR-014
- **Title:** Fixed-Membership Majority Quorum Task Ownership
- **Status:** Accepted
- **Date:** 2026-12-13

---

## 1. Context

[ADR-013](ADR-013-exclusive-task-ownership-and-lease-protocol.md) adopted Single-Vote Fixed-Membership Unanimous Acknowledgement (`N`-of-`N`) over membership `M`, while requiring automatic task reassignment when a robot crashes (`FR-029`).

A distributed-membership audit identified a fundamental contradiction in that design:
1. Suppose four robots (`R1, R2, R3, R4`) run and `R4` permanently crashes. Under strict `N`-of-`N` unanimity, `R1, R2, R3` cannot collect `R4`'s acknowledgement unless `M` is reconfigured.
2. However, heartbeat timeout alone cannot prove whether `R4` permanently crashed or is merely partitioned. Allowing two partitions (`{R1, R2}` and `{R3, R4}`) to unilaterally remove unreachable members creates **two conflicting ownership configurations** and breaks single-owner safety.

This ADR supersedes [ADR-013](ADR-013-exclusive-task-ownership-and-lease-protocol.md) by replacing `N`-of-`N` unanimity with a **Static Fixed-Membership Majority Quorum (`Q = floor(N / 2) + 1`)** per run, durable single-vote records per `(task_id, ownership_epoch)`, explicit ownership certificates, and lease-protected epoch transitions—without dynamic membership reconfiguration or full Raft/Paxos replication in the MVP.

## 2. Problem Statement

How can EdgeFleet support single-robot crash task reassignment (`FR-029`) while preventing split-brain ownership across network partitions (`FR-028`, `FR-037`) without introducing dynamic membership reconfiguration or full Raft consensus?

## 3. Decision Drivers

- **Single-crash liveness (`FR-029`):** A `3`- or `4`-robot MVP fleet must tolerate `1` crashed robot without blocking reassignment or new task allocation.
- **Zero split-brain configurations:** Partitioned subsets must never independently mutate membership `M` to form incompatible quorums.
- **Mathematical quorum intersection:** Any two conflicting claims within the same `(task_id, ownership_epoch)` must be prevented by overlapping majorities.
- **Explicit cross-epoch safety:** Lease expiry and timing rules must separately protect transitions from `epoch` to `epoch + 1`.
- **MVP simplicity:** Avoid Raft/Paxos log replication while keeping protocol semantics verifiable.

## 4. Alternatives Considered

### Option A: Strict Unanimous Fixed Membership (`N`-of-`N`, ADR-013)
- **Summary:** All `N` original members must acknowledge every claim; membership never changes during a run.
- **Pros:** Simplest voting check (`|acks| == N`).
- **Cons:** **Cannot satisfy `FR-029`** when any robot permanently crashes (unless an external administrative reset/reconfiguration intervenes). Blocking all task progress on 1 robot crash in a 3–4 robot fleet is unacceptable for fault-tolerance goals.

### Option B: Fixed-Membership Majority Quorum (`Q = floor(N / 2) + 1`) + Lease-Protected Epochs (Chosen)
- **Summary:** Static membership `M` established before run start; confirmation requires `Q = floor(N / 2) + 1` single-vote ACKs from `M` within `(task_id, ownership_epoch)` plus lease-protected epoch transitions. No unilateral removal of unreachable robots and no dynamic membership reconfiguration during an active run.
- **Pros:** Satisfies `FR-029` for single-robot crashes whenever `N >= 3` (`N=3 -> Q=2`, `2` alive `>= 2`; `N=4 -> Q=3`, `3` alive `>= 3`; `N=10 -> Q=6`); two strict majorities of `M` always intersect in `>= 1` voter; prevents split-brain without dynamic reconfiguration or Raft.
- **Cons:** Symmetric partitions (`2-2` when `N=4`) and minority partitions (`1` when `N=3` or `N=4`) cannot reach `Q`, intentionally halting new allocation in those subsets (safety over availability); `N < 3` cannot tolerate a crash.

## 5. Decision

Supersede [ADR-013](ADR-013-exclusive-task-ownership-and-lease-protocol.md) and adopt **Static Fixed-Membership Majority Quorum (`Q = floor(N / 2) + 1`) with Durable Single-Vote Records and Lease-Protected Epoch Transitions**:

### 5.1 Membership Configuration Rules

| Field / Rule | Specification |
|--------------|---------------|
| **`configuration_id`** | Immutable unique identifier for the run's fleet configuration (e.g., deterministic hash/ID of `run_id` + sorted `M`) |
| **Membership Set `M`** | Sorted immutable tuple/set of all participating `robot_id`s established at initialization |
| **Membership Size `N`** | `len(M)` (`N >= 3` required for single-crash reassignment fault tolerance; for `N = 2`, `Q = 2`, so 0 crashes tolerated) |
| **Required Quorum `Q`** | `floor(N / 2) + 1` (`N=3 -> Q=2`, `N=4 -> Q=3`, `N=10 -> Q=6`) |
| **Activation Time** | Activated prior to tick `0` (`Flow 1`/`Flow 2` initialization barrier) |
| **Immutability** | Strictly immutable for the entire active simulation run; **no unilateral removal** of unreachable robots and **no dynamic membership reconfiguration** (dynamic reconfiguration deferred to post-MVP ADR) |
| **Initial Establishment** | Loaded identically into every agent from the validated scenario configuration before tick `0` |
| **Robot Rejoin** | A restarted robot rejoins only its original `configuration_id` (same `M` and `Q`) and obeys restart vote/cooldown rules (`Section 5.2`) |
| **Stale Membership Messages** | Any message with `msg.configuration_id != active_configuration_id` is rejected immediately and logged |

### 5.2 Quorum Intersection, Voting, and Ownership Certificates

**Quorum-Intersection Property (Same `(task_id, ownership_epoch)`):**
For any two subsets $S_1, S_2 \subseteq M$ with $|S_1| \ge Q$ and $|S_2| \ge Q$ where $Q = \lfloor N/2 \rfloor + 1$:
$$|S_1 \cap S_2| = |S_1| + |S_2| - |S_1 \cup S_2| \ge 2(\lfloor N/2 \rfloor + 1) - N \ge 1$$
Thus every pair of majorities intersects in at least one member $v \in M$. Because $v$ casts **at most one durable vote** per `(task_id, ownership_epoch)` within `configuration_id`, two conflicting ownership certificates cannot both collect $Q$ votes in the same `(task_id, ownership_epoch)`, provided vote durability and membership immutability hold. *(Note: Quorum intersection alone does **not** protect across different epochs `epoch` vs. `epoch + 1`; cross-epoch safety is enforced separately by leases in Section 5.3.)*

**Exact Message & Certificate Semantics** (every vote carries `task_id`, `ownership_epoch`, `configuration_id`, `claim_id`, `voter_id`):
- **`TaskClaimProposal(task_id, ownership_epoch, configuration_id, claim_id, claimant_id, bid_score, propose_tick, propose_lease_ttl)`:** Broadcast after `BID_WINDOW_CLOSED`; provisional only (**execution prohibited**).
- **`TaskClaimAck(task_id, ownership_epoch, configuration_id, claim_id, voter_id)`:** Single-vote approval cast at most once per `(task_id, ownership_epoch)` by a member of `M`. (Claimant's own vote counts toward `Q` only if recorded in its durable single-vote store for `claim_id`).
- **`TaskClaimNack(task_id, ownership_epoch, configuration_id, claim_id, voter_id, voted_claim_id, current_epoch)`:** Rejection returned when `voter_id` already voted for `voted_claim_id != claim_id` in `(task_id, ownership_epoch)` or holds a higher `current_epoch`.
- **`TaskOwnershipCertificate(task_id, ownership_epoch, configuration_id, claim_id, owner_id, ack_votes, lease_start, lease_expires_at)`:** Proof holding `>= Q` distinct valid `TaskClaimAck` records for identical `(task_id, ownership_epoch, configuration_id, claim_id)`.
- **`TaskClaimRelease(task_id, ownership_epoch, configuration_id, claim_id, owner_id, reason)`:** Explicit voluntary release upon `TASK_COMPLETED`, `no_path`, or yield.

**Nine Core Voting & Certificate Rules:**
1. **One Vote per `(task_id, ownership_epoch)`:** Each peer records `voted_claim[(configuration_id, task_id, ownership_epoch)] = claim_id` durably before transmitting `TaskClaimAck`.
2. **Duplicate ACK Handling:** `TaskOwnershipCertificate` deduplicates ACKs by `voter_id`; duplicate ACKs from the same voter never count twice toward `Q`.
3. **Reordered ACK Handling:** Out-of-order ACKs matching the current active `(configuration_id, task_id, ownership_epoch)` and valid `propose_lease_ttl` are accepted; stale-epoch ACKs are discarded.
4. **Conflicting Proposal Rejection:** Any proposal with `claim_id != voted_claim` in the same epoch or `msg.ownership_epoch < local_epoch` receives `TaskClaimNack`.
5. **Quorum Calculation:** Confirmed iff `len(distinct_valid_voters) >= Q` where every `voter_id in M`.
6. **Certificate Validation:** Valid iff `configuration_id` matches active run, `ownership_epoch == current_known_epoch`, `len(unique_voters_in_M) >= Q`, all ACKs share identical `(task_id, ownership_epoch, claim_id)`, and lease is unexpired.
7. **Stale Certificate Rejection:** Any certificate with `cert.configuration_id != active`, `cert.ownership_epoch < local_known_epoch`, or expired lease is rejected.
8. **Durable Vote Persistence:** Agents persist `(voted_claim, latest_known_epoch, active_certificates)` durably before emitting ACKs or confirmations.
9. **Agent Restart Handling:** If durable state survives restart, reload votes/epochs/certificates and honor existing leases; if volatile vote state is **lost** on restart, the agent **MUST forfeit pre-crash tasks, learn `latest_known_epoch` from peers, and wait out a mandatory cooldown `>= max(propose_lease_ttl, claim_lease_ttl) + safety_margin` before voting or claiming**.

**Verification Trust Boundary:** In the deterministic Python simulation (`ADR-009`), `voter_id` authenticity on `TaskClaimAck` is enforced by the in-process `SimulatedP2PTransport` without cryptographic signatures (**simulation-level verified acknowledgements**). For future networked QUIC deployments (`ADR-006`), `TaskClaimAck` authenticity requires **cryptographically authenticated peer identities** (e.g., mTLS/certificate-bound `robot_id` verification deferred to Phase 14 security design).

### 5.3 Lease and Epoch Transitions (Separate from Quorum Intersection)

Because a voter *can* vote for `R1` in `epoch = 1` and later vote for `R2` in `epoch = 2`, **cross-epoch exclusivity requires lease-protected epoch transitions**:
- **Previous Ownership Certificate:** Held by `owner_1` in `epoch = k` with `[lease_start, lease_expires_at]`.
- **Owner Stop Deadline (`owner_stop_deadline`):** `owner_1` MUST cease executing `task_id` before `owner_stop_deadline <= lease_expires_at` unless it successfully renews/holds valid lease margins.
- **Reassignment Eligibility & New Epoch (`epoch = k + 1`):** Peers MUST NOT vote or propose in `epoch = k + 1` until **either** (a) a valid `TaskClaimRelease` from `owner_1` for `epoch = k` is received, **or** (b) `current_time >= peer_reclaim_time > owner_stop_deadline` (full lease expiry confirmed).
- **Voting Eligibility in Next Epoch:** Only after release or lease expiry does local `current_epoch[task_id]` advance to `k + 1`, resetting per-epoch vote locks strictly for `k + 1` while keeping `k` permanently closed.
- **Shared Simulation Clock vs. Distributed Clocks:**
  - *Simulation MVP (`ADR-004`):* Uses the shared integer `sim_tick` clock (`drift = 0`). `owner_stop_tick <= lease_expires_at_tick < peer_reclaim_tick` holds deterministically.
  - *Future Multi-Host QUIC Deployment:* Independently deployed processes do **not** share a tick clock and must use local `time.monotonic()` clocks with bounded drift rate `rho` and max one-way delay `Delta_max`:
    `owner_stop_local <= lease_start + L * (1 - rho) - Delta_max` and `peer_reclaim_local >= propose_time + L * (1 + rho) + 2 * Delta_max`.
    If actual message delay exceeds `Delta_max`, clock drift exceeds `rho`, or an OS/GC pause stalls an owner past its stop deadline, cross-host lease exclusivity can break—requiring stronger fencing or consensus if deployed over unbounded-delay WANs.
- **Restarted Robot Epoch Sync:** A restarted robot discovers `latest_known_epoch` from peer heartbeats, `TaskClaimNack.current_epoch`, or active `TaskOwnershipCertificate` broadcasts and refuses to vote in stale epochs; volatile vote-state loss forces the full `>= max_lease_ttl` cooldown so it cannot cast a conflicting second vote in an in-flight epoch.

### 5.4 Analysis of Twelve Adversarial Scenarios

| # | Scenario | Available `M` | `Q` | Votes Received | Valid Cert? | Execution Permitted? | Reassignment Permitted? | Recovery Behaviour |
|---|----------|---------------|-----|----------------|-------------|----------------------|-------------------------|--------------------|
| 1 | `N=3`, 1 crash | `2` of `3` | `2` | `2` (`>= Q`) | **Yes** | **Yes** (after confirm) | **Yes** (after lease expiry at `epoch+1`) | 2 survivors form majority, reassign crashed robot's task |
| 2 | `N=4`, 1 crash | `3` of `4` | `3` | `3` (`>= Q`) | **Yes** | **Yes** (after confirm) | **Yes** (after lease expiry at `epoch+1`) | 3 survivors form majority, reassign crashed robot's task |
| 3 | `N=3` split `2 - 1` | Maj `2`, Min `1` | `2` | Maj `2`, Min `1` | **Maj:** Yes. **Min:** No | **Maj:** Yes. **Min:** No new | **Maj:** Yes (after lease expiry). **Min:** No | Majority progresses; isolated minority holds safely |
| 4 | `N=4` split `2 - 2` | `2` vs `2` | `3` | `2` vs `2` (`< Q`) | **No** (neither side) | **No** new tasks | **No** (both `< Q`) | Both partitions pause new allocations; zero split-brain; resume on heal |
| 5 | `N=4` split `3 - 1` | Maj `3`, Min `1` | `3` | Maj `3`, Min `1` | **Maj:** Yes. **Min:** No | **Maj:** Yes. **Min:** No new | **Maj:** Yes (after lease expiry). **Min:** No | Majority progresses; isolated node holds safely |
| 6 | Confirmed owner isolated in minority | Maj `>= Q`, Owner `1` | `Q` | Owner `< Q`, Maj `>= Q` | Owner's old cert valid until `owner_stop_deadline` | **Owner:** Must stop at `owner_stop_deadline`. **Maj:** Only at `epoch+1` | **Yes** on majority *after* old lease expires | Owner halts task at stop deadline; majority reassigns cleanly at `epoch+1` |
| 7 | Owner crashes before lease expiry | `N-1 >= Q` (`N>=3`) | `Q` | `0` until expiry | **No** new cert until expiry | **No** during pre-expiry wait | **Delayed** until `peer_reclaim_time` | Peers wait out lease expiry, then advance to `epoch+1` and reassign |
| 8 | Owner crashes after lease expiry | `N-1 >= Q` (`N>=3`) | `Q` | `>= Q` in `epoch+1` | **Yes** (in `epoch+1`) | **Yes** (new owner in `epoch+1`) | **Yes** immediately | Expired lease opens `epoch+1`; survivors reassign immediately |
| 9 | Robot restarts with stale state | `N` (`M` unchanged) | `Q` | Restarted barred during cooldown | Old stale cert rejected | **No** for pre-crash task | Only via peers at `epoch+1` | Syncs latest `epoch` from peers/NACK; waits `>= max_lease_ttl` cooldown if volatile state lost |
| 10 | Delayed cert from older `epoch` | `N` (now at `epoch+1`) | `Q` | Old epoch `epoch` | **No** (stale `epoch < current`) | **No** | Already in `epoch+1` | Peers reject stale certificate immediately |
| 11 | Conflicting membership config proposals | `M` immutable | `Q` | Rejected | **No** (`config_id` mismatch) | **No** | N/A | Dynamic reconfig rejected; original `configuration_id` remains authoritative |
| 12 | Two simultaneous reassignment attempts | `>= Q` | `Q` | Split or 1 wins `>= Q` in `epoch+1` | At most **1** in `epoch+1` | **Yes** only if `>= Q` confirmed | At most 1 succeeds | Single-vote intersection allows <= 1 cert; if split `< Q`, lease expires and `epoch+2` retries |

### 5.5 Guarantee Classification Table

| Guarantee | Connected | Single Crash (`N >= 3`) | Minority / Symmetric Partition (`< Q`) | Recovery (Partition Heal) |
|-----------|-----------|-------------------------|--------------------------------------|---------------------------|
| **Exclusive ownership certificate (per `(task_id, epoch)`)** | **Guaranteed under stated assumptions** (static `M`, durable single vote, sim transport integrity) | **Guaranteed under stated assumptions** | **Guaranteed under stated assumptions** (`< Q` cannot form certificate; majority `>= Q` forms at most 1; multi-host unbounded clock/delay violation = *Not guaranteed* across epochs) | **Guaranteed under stated assumptions** (stale epochs rejected) |
| **Duplicate task execution prevention** | **Guaranteed under stated assumptions** (no provisional execution + lease-protected epochs) | **Guaranteed under stated assumptions** (after `lease_expires_at` + `owner_stop_deadline`) | **Guaranteed under stated assumptions** in simulation (`ADR-004` shared tick); in multi-host asynchronous WANs violating `Delta_max`/`rho`, *Not guaranteed* across epoch boundary | **Guaranteed under stated assumptions** |
| **New-task allocation progress** | **Guaranteed under stated assumptions** | **Guaranteed under stated assumptions** (`N - 1 >= Q` for `N >= 3`) | **Not guaranteed** (deliberately pauses when reachable peers `< Q`, e.g., `2-2` split on `N=4` or minority `1`) | **Guaranteed under stated assumptions** once `>= Q` peers reconnect |
| **Failed task reassignment (`FR-029`, `FR-038`)** | N/A | **Guaranteed under stated assumptions** for `N >= 3` after lease expiry (*Not guaranteed* for `N < 3`) | **Not guaranteed** inside `< Q` partition (*Guaranteed* on `>= Q` majority partition after lease expiry) | **Guaranteed under stated assumptions** |
| **Local collision safety (`ADR-003`, `ADR-011`)** | **Guaranteed under stated assumptions** | **Guaranteed under stated assumptions** | **Guaranteed under stated assumptions** (independent of task allocation) | **Guaranteed under stated assumptions** |

**Safety-versus-Availability Trade-off:** EdgeFleet explicitly prioritizes **exclusive ownership safety over availability** when fewer than `Q = floor(N / 2) + 1` members of fixed `M` are reachable (e.g., a symmetric `2-2` split on 4 robots stalls new assignments rather than allowing unilateral membership shrinkage and split-brain execution), while tolerating single-robot crashes whenever `N >= 3`.

## 6. Detailed Rationale

Static fixed membership paired with `Q = floor(N / 2) + 1` majority quorum resolves `ADR-013`'s permanent-crash deadlock for `3–4`+ robot fleets without risking split-brain dynamic reconfiguration or introducing full Raft state machines. Keeping lease-based epoch transitions explicitly separate from same-epoch quorum intersection ensures neither implementers nor evaluators conflate the two safety arguments.

## 7. Positive Consequences

- Satisfies `FR-029` single-crash reassignment for `N >= 3` (`3`- and `4`-robot MVP fleets and `10`/`25+` scale fleets).
- Eliminates unilateral membership-removal split-brain completely.
- Clear verification targets for all 12 adversarial scenarios in Phase 7 (`7.8`).

## 8. Negative Consequences

- Requires `N >= 3` robots to tolerate 1 crash (`N = 2` has `Q = 2`, leaving 0 crash tolerance).
- A symmetric `2-2` partition on `N = 4` stalls new task allocation until connectivity heals.
- Requires durable vote persistence (or full cooldown on volatile restart).

## 9. Risks and Mitigations

| Risk | Mitigation |
|------|------------|
| `N = 4` splits `2-2`, pausing new assignments | Explicit safety-over-availability trade-off; `N = 3` (`Q=2`) or `N = 5` (`Q=3`) avoid symmetric `2-2` ties, and local movement safety continues |
| Multi-host clock/delay violation across epochs | Strictly bound `Delta_max`/`rho` in multi-host mode (`Section 5.3`) and document that unbounded WAN delays require consensus/fencing |
| Dynamic fleet joining/leaving needed post-MVP | Explicitly deferred to a future dynamic-reconfiguration ADR after MVP completion |

## 10. Implementation Implications

- Implement `MembershipConfig(configuration_id, members, quorum)`, `TaskClaimProposal`, `TaskClaimAck`, `TaskClaimNack`, `TaskOwnershipCertificate`, `TaskClaimRelease`, durable vote store, and lease-protected epoch manager in Phase 7 (`7.2`–`7.6`).
- Update `PRODUCT_SPEC.md` `FR-028`, `FR-029`, `FR-037`, `FR-038` and `ARCHITECTURE.md` to reference `ADR-014`.

## 11. Verification Strategy

- Phase 7 (`7.8`) must execute automated protocol tests covering all **12 scenarios** in Section 5.4 (these cannot be proven by documentation inspection alone and require executable tests).

## 12. References

- [ADR-013](ADR-013-exclusive-task-ownership-and-lease-protocol.md) (Superseded)
- [ADR-012](ADR-012-task-ownership-lifecycle-and-partition-policy.md) (Superseded)
- [ADR-008](ADR-008-decentralized-task-allocation.md) (Superseded)
- [ROADMAP.md](../../ROADMAP.md) — Phase 7 (`7.1`–`7.8`) & `9.4`
- [PRODUCT_SPEC.md](../PRODUCT_SPEC.md) — `FR-026`–`FR-030`, `FR-037`, `FR-038`
- [ARCHITECTURE.md](../ARCHITECTURE.md) — Sections 2.F, 7 (Flows 4 & 8), 8

## 13. Related ADRs

- [ADR-004](ADR-004-simulation-time-and-scheduling.md) (Simulation Time and Tick Scheduling)
- [ADR-006](ADR-006-p2p-transport.md) (P2P Transport Selection)
- [ADR-007](ADR-007-message-serialization.md) (Message Serialization)
- [ADR-013](ADR-013-exclusive-task-ownership-and-lease-protocol.md) (Superseded Exclusive Task Ownership and Lease Protocol)

---

## 14. Epoch Fencing Amendment (2026-12-13)

The accepted decision (**Static Fixed-Membership Majority Quorum `Q = floor(N / 2) + 1` with Lease-Protected Epochs**) is **retained** and strengthened with mandatory **Epoch Fencing** rules:

### A. Seven Mandatory Preconditions Before Task Execution

Holding a majority `TaskOwnershipCertificate` for a newer `ownership_epoch` **does NOT automatically authorize immediate task execution**. Before an agent may transition to `TASK_ACTIVE` and execute pickup/drop-off actions, all seven fencing preconditions must hold:

1. **Previous Certificate Invalidated:** Any prior `TaskOwnershipCertificate` for `task_id` in earlier epochs is no longer valid (terminated via explicit `TaskClaimRelease` or lease expiration).
2. **Previous Lease Safely Expired:** The previous owner's execution lease has safely expired (`current_time >= peer_reclaim_time > owner_stop_deadline`, or valid release received within the previous epoch).
3. **Strict Epoch Monotonicity:** The new `ownership_epoch` is strictly greater than every previously known epoch for `task_id` (`new_epoch > prev_epoch`).
4. **Full Vote Binding:** Every `TaskClaimAck` in `TaskOwnershipCertificate` binds identically to `(task_id, configuration_id, ownership_epoch, claim_id)`.
5. **Durable Vote Recording:** Every voter contributing an ACK has durably recorded `voted_claim[(configuration_id, task_id, ownership_epoch)] = claim_id` prior to emitting its `TaskClaimAck`.
6. **Restart Recovery Gate:** A restarted agent with unavailable or stale voting state **cannot** participate in voting or task claiming until state recovery succeeds (reloading durable vote/epoch state, or completing the full `>= max_lease_ttl` recovery cooldown plus epoch synchronization).
7. **Simulation Execution Layer Epoch Fencing:** Every task-execution proposal (e.g., pickup, drop-off, or active-task progression step) submitted to `SimulationEngine` carries its fencing token `(task_id, ownership_epoch, claim_id)`. The simulation execution layer tracks the highest valid/active `ownership_epoch` (and lease validity) per `task_id` and **actively rejects proposals carrying an expired, stale, or superseded `ownership_epoch`**, without centrally choosing bids or allocating tasks.

### B. Networked Deployment Timing Assumption & Non-Claim Boundary

- **Additional Networked Assumption:** In future multi-host networked deployments (`ADR-006`), cross-epoch safety relies on the additional assumption that **local lease enforcement on every robot host is correct within the defined clock-drift (`rho`) and message-delay (`Delta_max`) bounds**.
- **Explicit Non-Claim:** EdgeFleet **does NOT claim protection against an arbitrarily delayed or non-compliant old owner** (e.g., a host experiencing an unbounded OS/GC pause past `owner_stop_deadline`, clock drift exceeding `rho`, or buggy/compromised firmware ignoring its local lease expiry) **unless an effective external fencing mechanism enforces epoch tokens at the shared resource/station**.

### C. Simulation-Level Fencing vs. Physical Robot Execution Enforcement

| Enforcement Layer | Mechanism | Guarantees & Scope |
|-------------------|-----------|--------------------|
| **Simulation-Level Fencing (`SimulationEngine`)** | `SimulationEngine` Stage 4 (`ADR-001`) maintains authoritative `task_fencing_epoch[task_id]` and lease bounds, rejecting any task action proposal with `msg.ownership_epoch < task_fencing_epoch[task_id]` or expired lease | Deterministic, atomic backstop within the simulated world; prevents stale-epoch tasks from mutating world state without centralizing task allocation |
| **Physical Robot Execution Enforcement (Future Hardware)** | (1) Local robot watchdog/controller enforces `owner_stop_deadline` via bounded `time.monotonic()` lease timers (`rho`, `Delta_max`), AND (2) physical workstation/resource controllers (e.g., pickup/drop-off station interlocks or PLC endpoints) verify monotonic `ownership_epoch` fencing tokens before dispensing/accepting loads | Required for real-world hardware because physical AMRs do not share an atomic `SimulationEngine`; without resource-side token verification, physical enforcement cannot stop an arbitrarily stalled or non-compliant old robot |
