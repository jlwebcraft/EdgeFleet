# ADR-013: Exclusive Task Ownership and Lease Protocol

- **ADR Number:** ADR-013
- **Title:** Exclusive Task Ownership and Lease Protocol
- **Status:** Superseded by [ADR-014](ADR-014-fixed-membership-majority-quorum-ownership.md)
- **Date:** 2026-12-13

> **Superseded Notice (2026-12-13):** This ADR is superseded by [ADR-014: Fixed-Membership Majority Quorum Task Ownership](ADR-014-fixed-membership-majority-quorum-ownership.md), which replaces `N`-of-`N` unanimous acknowledgement (which blocked `FR-029` single-crash reassignment) with static fixed-membership majority quorum (`Q = floor(N / 2) + 1`), durable single votes, explicit `TaskOwnershipCertificate` verification, and lease-protected epoch transitions.

---

## 1. Context

[ADR-012](ADR-012-task-ownership-lifecycle-and-partition-policy.md) superseded [ADR-008](ADR-008-decentralized-task-allocation.md) to introduce an 8-state task ownership lifecycle, prohibit provisional execution, and pause new claims under unverified peer membership.

A final targeted audit of `ADR-012` identified two remaining protocol ambiguities:
1. `ADR-012` allowed a claim to confirm via *either* peer ACKs *or* a passive `C`-tick silence window without explicitly prohibiting a peer from acknowledging conflicting claims within the same `(task_id, ownership_epoch)`.
2. `ADR-012` did not separate shared-tick simulation leases from independent wall-clock multi-host leases, nor specify restart state-persistence/cooldown requirements.

This ADR supersedes [ADR-012](ADR-012-task-ownership-lifecycle-and-partition-policy.md) to establish an explicit formal ownership invariant, single-vote unanimous peer acknowledgement within an epoch, explicit lease timing assumptions, and a full adversarial audit across 10 protocol failure scenarios.

## 2. Problem Statement

What minimal decentralized voting, epoch, lease-timing, and restart rules establish single-owner safety under connected operation and defined crashes while remaining strictly honest about guarantees under network partitions and lost volatile state?

## 3. Decision Drivers

- **Formal epoch-scoped exclusivity:** Prevent two robots from holding confirmed certificates in the same `(task_id, ownership_epoch)` under connected operation.
- **No unnecessary consensus complexity:** Avoid Raft/Paxos leader election while ensuring peers cannot equivocate on votes.
- **Explicit clock & restart assumptions:** Never assume independent distributed processes automatically share a simulation tick clock or survive crashes with intact RAM.
- **Honest availability & partition trade-offs:** Explicitly document when liveness stalls rather than over-claiming partition tolerance + exclusive ownership.

## 4. Alternatives Considered

### Option A: Passive `C`-Tick Silence Guard Only (Original ADR-012 Fallback)
- **Summary:** Winner confirms if no higher-priority proposal arrives within `C` ticks.
- **Pros:** Fewer ACK messages.
- **Cons:** Delayed proposals arriving after `C` ticks or asymmetric packet drops can allow two robots to confirm in the same epoch without peer vote uniqueness.

### Option B: Majority-Quorum Consensus (Raft/Paxos)
- **Summary:** Replicated majority-quorum log per task.
- **Pros:** Survives minority partitions.
- **Cons:** High protocol/implementation complexity for MVP; still requires persistent log storage and leader election.

### Option C: Single-Vote Fixed-Membership Unanimous Acknowledgement + Epoch Leases (Chosen)
- **Summary:** Within a known peer membership set `M`, every peer casts **at most one** acknowledgement vote per `(task_id, ownership_epoch)` (`voted_claim[(task_id, epoch)]`). Confirmation requires unanimous `TaskClaimAck` from all members of `M` within `propose_lease_ttl`, backed by bounded `claim_lease_ttl` and monotonic `ownership_epoch` increments on expiry/reassignment. When any member is unreachable or peer view is unverified, agents pause new task claims conservatively.
- **Pros:** Mathematically enforces at most one confirmed certificate per `(task_id, epoch)` by the pigeonhole principle (without Raft); simple to implement and test.
- **Cons:** **Availability limitation:** If **even one** fixed member is unreachable (unconfirmed disconnect or partition), unanimous acknowledgement cannot succeed and **new task allocation pauses** until connectivity recovers or single-robot fault isolation is explicitly verified.

## 5. Decision

Supersede [ADR-012](ADR-012-task-ownership-lifecycle-and-partition-policy.md) and adopt **Single-Vote Fixed-Membership Unanimous Acknowledgement with Epoch Leases and Conservative Hold**:

### 5.1 Formal Ownership Invariant and Record Model

> **Ownership Invariant:** For each `(task_id, ownership_epoch)`, **at most one** robot may hold a valid confirmed ownership certificate (`TaskOwnershipCertificate`).

Every ownership record and protocol message carries:
- **`task_id`:** Unique task identifier.
- **`ownership_epoch`:** Monotonically increasing integer generation (`epoch >= 1`) for `task_id`; incremented whenever an expired/released claim re-opens `task_id` for reassignment.
- **`claim_id`:** Globally unique claim identifier `(robot_id, epoch, claim_seq)`.
- **`claiming_robot`:** Originating `robot_id`.
- **`confirmation_evidence`:** Set of unique signed/validated `TaskClaimAck(task_id, ownership_epoch, claim_id, voter_id)` receipts covering **all** active members in membership `M` (for `|M| >= 1`).
- **`lease_validity` & `expiry`:** Bounded `propose_lease_ttl` (for `CLAIM_PROPOSED`) and `claim_lease_ttl` (`expires_at_tick` in simulation, or bounded monotonic duration in future multi-host mode) refreshed during `TASK_ACTIVE` via periodic heartbeats.
- **`release`:** Explicit `TaskClaimRelease(task_id, ownership_epoch, claim_id, reason)` upon `TASK_COMPLETED`, `no_path`, or reconciliation yield.
- **`reassignment`:** Permitted only after current `claim_lease_ttl` expires or explicit release/verified robot failure occurs, advancing `ownership_epoch` to `epoch + 1` before opening a new bid cycle (`FR-029`, `FR-038`).

### 5.2 Voting, Single-Vote Non-Equivocation, and Confirmation Rules

1. **8-State Lifecycle Retained (`ADR-012`):** `TASK_ADVERTISED` → `BID_SUBMITTED` → `BID_WINDOW_CLOSED` → `CLAIM_PROPOSED` (provisional, **execution prohibited**) → `CLAIM_CONFIRMED` → `TASK_ACTIVE` → `TASK_COMPLETED`, with `CLAIM_EXPIRED_OR_RELEASED` returning to `TASK_ADVERTISED` at `epoch + 1`.
2. **Single-Vote Rule per `(task_id, ownership_epoch)`:**
   - Upon receiving a valid `TaskClaimPropose` for `(task_id, epoch)`, each peer `p` checks its local vote table `voted_claim[(task_id, epoch)]`.
   - If `p` has **not** yet voted in `(task_id, epoch)` (and `propose` matches the deterministic winning bid or no valid conflicting vote exists), `p` records `voted_claim[(task_id, epoch)] = claim_id` and sends `TaskClaimAck(task_id, epoch, claim_id, p)`.
   - If `p` already recorded a different `claim_id' != claim_id` for `(task_id, epoch)`, `p` **MUST NOT** acknowledge `claim_id`; it returns `TaskClaimNack(task_id, epoch, claim_id, voted_claim_id=claim_id')`.
3. **Unanimous Confirmation Requirement & Availability Limitation:**
   - A claimant transitions from `CLAIM_PROPOSED` to `CLAIM_CONFIRMED` **only** when it holds valid `TaskClaimAck` from **100% of verified active peers in `M`** before `propose_lease_ttl` expires.
   - **Explicit Availability Limitation:** Because every active member of `M` must acknowledge a claim, **if even one member is unreachable, partitioned, or fails to respond before `propose_lease_ttl`, confirmation stalls** and the proposal expires safely without execution. (Single-crash exception: if a unit is explicitly marked `failed`/`offline` by simulator health or confirmed fault isolation across `M \ {failed}`, `M` excludes the confirmed-failed unit only for subsequent `epoch + 1` assignments after the crashed unit's lease expires).
4. **Provisional Execution Prohibition:** A robot **MUST NOT** move toward pickup or emit `TASK_ACTIVE` while in `CLAIM_PROPOSED`.

### 5.3 Timing, Clock, and Agent Restart Assumptions

1. **Clock Defining Lease Expiry:**
   - **In the deterministic Python Simulation MVP (`ADR-001`, `ADR-004`, `ADR-009`):** Lease expiry uses the **shared logical simulation `tick` clock**. Clock drift across simulated agents is `0`.
   - **In future multi-process / networked QUIC deployments (`ADR-006`, `ADR-009`):** Independently deployed robot processes **do NOT share a global simulation clock**. Each host uses an **independent monotonic local clock** (`time.monotonic()`) with explicit **bounded clock-drift rate `rho`** and **bounded maximum one-way message delay `Delta_max`**.
2. **Timing Safety Margin (Multi-Host Mode):** To prevent a lagged owner from believing its lease is still active after peers declare expiry, owner lease validity must end conservatively earlier than peer reassignment eligibility:
   `owner_local_stop_time <= lease_start + L * (1 - rho) - Delta_max`, while peers wait `peer_reclaim_time >= propose_time + L * (1 + rho) + 2 * Delta_max`.
3. **Violation of Timing Assumptions:** If actual message delay exceeds `Delta_max`, host clock drift exceeds `rho`, or a host experiences an unbounded OS/GC stall exceeding the safety margin, a previous owner could briefly act on an expired lease—therefore, cross-host networked exclusivity relies on bounded timing assumptions (best-effort/not unconditionally guaranteed over arbitrary asynchronous WAN delays).
4. **Agent Restart & Vote/Claim State Persistence:**
   - Because single-vote uniqueness relies on `voted_claim[(task_id, epoch)]` and active `claim_lease_ttl`:
     - **Option 1 (Preferred for persistent agents):** Persist `(voted_claim, active_certificates, last_known_epoch)` durably before sending `TaskClaimAck` or confirming ownership.
     - **Option 2 (Volatile-state restart fallback):** If an agent restarts with **lost volatile state**, it **MUST NOT** participate in voting or claiming for a mandatory recovery cooldown `>= max(propose_lease_ttl, claim_lease_ttl) + safety_margin`, and **MUST** discard/forfeit any pre-crash task ownership rather than resuming an unverified task.

### 5.4 Audit of Ten Adversarial Protocol Scenarios

| # | Scenario | Messages Exchanged | Local Ownership State | Confirmation Decision | Execution Permitted? | Recovery Behaviour |
|---|----------|--------------------|-----------------------|-----------------------|----------------------|--------------------|
| 1 | Two robots simultaneously submit bids | Both broadcast `TaskBid(task, epoch, score, id)` | Both in `BID_SUBMITTED` → `BID_WINDOW_CLOSED` | Deterministic rank selects single winner to propose | **No** during bidding | Losing bidder stands down |
| 2 | Two robots simultaneously propose as winners | Both broadcast `TaskClaimPropose(claim_1)` & `(claim_2)` for same epoch | Both in `CLAIM_PROPOSED`; peers vote at most once | Neither (or at most one) gets unanimous ACKs; split votes yield `< |M|` ACKs | **No** (provisional) | Proposals expire at `propose_lease_ttl`; re-bid at `epoch + 1` |
| 3 | One robot receives a delayed claim proposal | `TaskClaimPropose(claim_2)` arrives after peer already voted `claim_1` | Peer holds `voted_claim = claim_1` | Peer rejects `claim_2` with `TaskClaimNack(voted=claim_1)` | **No** for `claim_2` | `claim_2` aborts; `claim_1` proceeds if unanimous |
| 4 | Partition occurs before confirmation | Partitioned peer misses `TaskClaimPropose` or `TaskClaimAck` drops | Claimant stays in `CLAIM_PROPOSED` with `< |M|` ACKs | Confirmation fails (`propose_lease_ttl` expires) | **No** | Conservative hold on new claims; local collision safety retained |
| 5 | Partition occurs immediately after confirmation | `TaskClaimConfirm` sent; network splits before/during transit | Owner in `CLAIM_CONFIRMED`/`TASK_ACTIVE`; partitioned peers missing heartbeats | Owner already confirmed in `epoch`; disconnected peers cannot reach unanimous ACKs | **Owner:** Yes (with local safety). **Others:** No new claims | Disconnected peers pause new claims; any race reconciles on heal |
| 6 | Confirmed owner crashes | Owner stops sending heartbeats / emits `failed` | Peers detect crash timeout; owner's `claim_lease_ttl` expires | Lease invalidates at expiry (`CLAIM_EXPIRED_OR_RELEASED`) | **Crashed:** Halted. **Peers:** Wait for lease expiry | Remaining verified peers advance to `epoch + 1` and reassign (`FR-029`, `FR-038`) |
| 7 | Confirmed owner restarts with lost volatile state | Restarted agent emits `restart` / rejoins with empty RAM | Pre-crash task/vote memory lost | Restarted agent barred from voting/claiming during `>= max_lease_ttl` cooldown | **No** for pre-crash task | Old lease expires cleanly; restarted robot starts fresh on later epochs |
| 8 | Stale confirmation arrives after `epoch + 1` begins | Old `TaskClaimConfirm(epoch=1)` arrives when peers are at `epoch=2` | Peers hold `current_epoch = 2` | Rejected immediately (`msg.epoch < current_epoch`) | **No** | Stale message logged and discarded |
| 9 | Two agents attempt to claim same expired task | Both detect lease expiry and propose in `epoch + 1` | Both enter `BID_SUBMITTED`/`CLAIM_PROPOSED` for `epoch + 1` | Single-vote rule in `epoch + 1` allows at most one unanimous winner | **No** until `CLAIM_CONFIRMED` | Deterministic tie-break or retry at `epoch + 2` if votes split |
| 10 | Peer sends duplicate or reordered `TaskClaimAck` | Duplicate/reordered `TaskClaimAck(claim_id, voter_id, seq)` | Claimant stores ACKs in a deduplicated set keyed by `(epoch, claim_id, voter_id)` | Idempotent set insertion; duplicates do not double-count toward `|M|` | **Yes** only once `|unique_acks| == |M|` | Reordered ACKs from current epoch accepted; stale-epoch ACKs discarded |

### 5.5 Guarantee Classification Table

| Guarantee | Connected Network (Sim / Bounded LAN) | Single Crash (with Lease Expiry) | Network Partition | After Recovery (Partition Heal) |
|-----------|---------------------------------------|----------------------------------|-------------------|---------------------------------|
| **At most 1 confirmed certificate per `(task_id, epoch)`** | **Guaranteed under stated assumptions** (single-vote unanimous ACK + restart persistence/cooldown) | **Guaranteed under stated assumptions** (existing epoch expires before `epoch + 1` begins) | **Guaranteed under stated assumptions** (if partitioned sub-fleets enforce unanimous `M` ACKs, neither side confirms new claims; under independent multi-host clocks with unbounded delay/drift violating timing bounds, *Not guaranteed*) | **Guaranteed under stated assumptions** (stale lower-epoch messages rejected; new epoch requires restored `M`) |
| **Zero duplicate task execution** | **Guaranteed under stated assumptions** (no execution in `CLAIM_PROPOSED` + unique certificate) | **Guaranteed under stated assumptions** (wait full `claim_lease_ttl` before `epoch + 1` reassignment) | **Not guaranteed** if an owner confirmed *just before* an asymmetric partition and timing/restart assumptions are simultaneously violated; **Guaranteed** for *new* tasks paused by conservative hold | **Guaranteed under stated assumptions** after reconciliation cancels any pre-heal race and advances epoch |
| **New-task allocation liveness / progress** | **Guaranteed under stated assumptions** | **Best-effort** (pauses during fault timeout until failed unit is isolated/excluded at `epoch + 1`) | **Not guaranteed** (deliberately pauses under unanimous-ACK conservative hold when `>= 1` peer is unreachable) | **Guaranteed under stated assumptions** once full peer connectivity recovers |
| **Failure reassignment (`FR-029`, `FR-038`)** | N/A | **Guaranteed under stated assumptions** after `claim_lease_ttl` expires | **Not guaranteed** across split partitions (conservative hold blocks split-brain reassignment) | **Guaranteed under stated assumptions** |
| **Local collision safety (`ADR-003`, `ADR-011`)** | **Guaranteed under stated assumptions** | **Guaranteed under stated assumptions** | **Guaranteed under stated assumptions** (independent of task allocation) | **Guaranteed under stated assumptions** |

### 5.6 `FR-028` Scope Alignment

[PRODUCT_SPEC.md](../PRODUCT_SPEC.md) `FR-028` must remain explicitly scoped to:
- Guaranteeing zero duplicate execution in **connected fleets** (under stated timing, single-vote, and restart persistence/cooldown assumptions) and **defined single-robot crash recovery** (after lease expiry and epoch increment);
- **Pausing new task claims** conservatively whenever peer membership cannot be verified (accepting reduced liveness when any peer is unreachable); and
- **Deterministically reconciling** any abrupt pre-detection boundary race upon recovery—rather than claiming unconditional exclusive ownership under arbitrary partitions.

## 6. Detailed Rationale

Requiring single-vote non-equivocation per `(task_id, ownership_epoch)` plus unanimous acknowledgement from verified active peers gives EdgeFleet an exact, mathematically sound safety proof in connected operation without implementing Raft/Paxos. Explicitly pairing it with shared-tick vs. independent-clock lease rules, restart cooldowns, and an honest guarantee-classification table ensures implementers never assume stronger distributed guarantees than the protocol actually provides.

## 7. Positive Consequences

- Closes the `C`-tick silence-window race and delayed-proposal vulnerability in `ADR-012`.
- Formalizes epoch incrementing so stale confirmations cannot resurrect expired claims.
- Explicitly specifies clock and restart assumptions for both simulation and future networked execution.

## 8. Negative Consequences

- Unanimous `N`-of-`N` peer acknowledgement stalls new task allocations whenever even one peer is unreachable until fault isolation or reconnection completes.
- Requires durable vote/lease storage or a full `max_lease_ttl` cooldown across agent restarts.

## 9. Risks and Mitigations

| Risk | Mitigation |
|------|------------|
| Split votes in `CLAIM_PROPOSED` prevent unanimous ACKs (`0` winners in `epoch`) | Only deterministic bid #1 from `BID_WINDOW_CLOSED` proposes; if delayed bids still split votes, lease expires quickly and `epoch + 1` resolves cleanly |
| Independent multi-host deployment violates `Delta_max` or `rho` clock drift | Enforce explicit timing assumptions in networked config (`Section 5.3`) and document that multi-host asynchronous WANs require stronger consensus |
| Documentation inspection alone cannot prove runtime state-machine bug freedom | Require executable unit/adversarial tests for all 10 scenarios in Phase 7 (`7.8`) before marking Phase 7 complete |

## 10. Implementation Implications

- Implement `TaskOwnershipCertificate`, `OwnershipEpoch`, `voted_claim[(task_id, epoch)]`, `TaskClaimAck`/`Nack`, `claim_lease_ttl`, and restart cooldown in Phase 7 (`7.2`–`7.6`).
- Update `PRODUCT_SPEC.md` `FR-028` and `ARCHITECTURE.md` to reference `ADR-013`.

## 11. Verification Strategy

- Phase 7 (`7.8`) must execute automated adversarial tests covering all **10 scenarios** in Section 5.4, asserting the ownership invariant (`<= 1` confirmed certificate per `(task_id, epoch)`), zero provisional execution, and zero collisions.

## 12. References

- [ADR-012](ADR-012-task-ownership-lifecycle-and-partition-policy.md) (Superseded)
- [ADR-008](ADR-008-decentralized-task-allocation.md) (Superseded)
- [ROADMAP.md](../../ROADMAP.md) — Phase 7 (`7.1`–`7.8`) & `9.4`
- [PRODUCT_SPEC.md](../PRODUCT_SPEC.md) — `FR-026`–`FR-030`, `FR-037`, `FR-038`
- [ARCHITECTURE.md](../ARCHITECTURE.md) — Sections 2.F, 7 (Flows 4 & 8), 8

## 13. Related ADRs

- [ADR-004](ADR-004-simulation-time-and-scheduling.md) (Simulation Time and Tick Scheduling)
- [ADR-006](ADR-006-p2p-transport.md) (P2P Transport Selection)
- [ADR-007](ADR-007-message-serialization.md) (Message Serialization)
- [ADR-012](ADR-012-task-ownership-lifecycle-and-partition-policy.md) (Superseded Task Ownership Lifecycle and Partition Policy)
