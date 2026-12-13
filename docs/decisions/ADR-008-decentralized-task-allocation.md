# ADR-008: Decentralized Task Allocation

- **ADR Number:** ADR-008
- **Title:** Decentralized Task Allocation
- **Status:** Superseded by [ADR-012](ADR-012-task-ownership-lifecycle-and-partition-policy.md)
- **Date:** 2026-12-13

> **Superseded Notice (2026-12-13):** This ADR is superseded by [ADR-012: Task Ownership Lifecycle and Partition Policy](ADR-012-task-ownership-lifecycle-and-partition-policy.md), which defines the formal 8-state ownership lifecycle, prohibits provisional execution, specifies lease-backed confirmation rules, and documents narrowed duplicate-ownership guarantees under network partitions.

---

## 1. Context

EdgeFleet robots must claim, execute, and reassign pickup-and-delivery tasks without a central fleet scheduler ([ROADMAP.md](../../ROADMAP.md) Phase 7, [PRODUCT_SPEC.md](../PRODUCT_SPEC.md) `FR-026`–`FR-030`, [ARCHITECTURE.md](../ARCHITECTURE.md) Section 2.F). While FastAPI or scenario generators may inject unallocated tasks into the shared warehouse environment, **robot task ownership must be determined purely through decentralized peer coordination**.

Crucially, P2P networks are subject to latency, packet loss, and temporary network partitions (`FR-020`, `FR-037`). Under asynchronous partitions, distributed systems face fundamental consistency vs. availability trade-offs (FLP / CAP constraints) that must be addressed honestly rather than hand-waved.

## 2. Problem Statement

Which decentralized task-allocation protocol should EdgeFleet adopt for the MVP, how does it handle contention, failures, and reassignments, and what explicit safety-versus-availability policy governs network partitions?

## 3. Decision Drivers

- **Zero central allocator:** No server, database lock, or Simulation Engine scheduler may assign tasks to robots.
- **Cost-aware efficiency:** Allocation should consider robot availability, battery/health, distance/ETA, current workload, and task priority (`FR-027`).
- **Deterministic tie-breaking & anti-churn:** Simultaneous claims must resolve cleanly without rapid task oscillation (`FR-028`, `FR-030`).
- **Honest partition safety:** Must not falsely claim global single-owner consensus across arbitrary network partitions; must degrade safely.

## 4. Alternatives Considered

### Option A: Peer-Based Auction / Bid-and-Claim Protocol (Contract-Net-Inspired)
- **Summary:** When an unallocated task appears in the shared environment, eligible robots compute a local deterministic bid cost (incorporating priority, availability, battery margin, distance/ETA, and workload), broadcast `TaskBid` announcements over P2P for a bounded bidding window, evaluate received peer bids identically via deterministic tie-breaking, and emit `TaskClaimConfirm` if they hold the winning bid.
- **Pros:** Truly decentralized; naturally incorporates multi-factor suitability (`FR-027`); deterministic tie-breaking prevents duplicate ownership under connected operation; straightforward failure reassignment.
- **Cons:** Multi-tick bidding window adds `~2–3` ticks of allocation latency; requires explicit conservative guard during network partitions.

### Option B: Greedy First-Come Deterministic Priority Claiming (No Bidding)
- **Summary:** Any idle robot immediately claims the nearest task with `robot_id` tie-breaking on collision.
- **Pros:** Lower message count and `1`-tick faster claim.
- **Cons:** Produces suboptimal assignments when a farther robot happens to claim first or ignores battery/workload differences across peers.

### Option C: Full Distributed Consensus (Raft / Paxos) per Task
- **Summary:** Run leader-based replicated state machine consensus across the robot fleet.
- **Pros:** Strong linearizable single-owner guarantee if majority quorum is reachable.
- **Cons:** Introduces leader election overhead, stalls all allocation whenever `< N/2 + 1` peers are reachable even for isolated local tasks, and adds disproportionate complexity to a hackathon AMR prototype.

## 5. Decision

Adopt a **Decentralized Peer Auction (Bid-and-Claim) Protocol with Conservative Partition Pause**:

1. **Task Visibility & Eligibility:** Unallocated tasks (`created`) are visible in the shared environment; only healthy, eligible agents with sufficient battery margin and capacity below workload limits compute bids.
2. **Bid Scoring & Window:** Eligible agents broadcast a `TaskBid(task_id, robot_id, bid_score, bid_tick, sequence)` over P2P during a short bounded bidding window (`W` ticks, e.g., `2` ticks).
3. **Deterministic Winner Selection:** Each agent evaluates all valid received bids for `task_id` using `(task_priority_match, lowest_bid_score, robot_id)`. If an agent is the unique winner after `W` ticks, it broadcasts `TaskAccept` / `TaskClaimConfirm` and transitions the task to `assigned` / `accepted`.
4. **Protocol Edge-Case Handling:**
   - **Simultaneous Claims & Conflicting Bids:** Resolved identically by all connected peers via `(bid_score, bid_tick, robot_id)` deterministic ordering; losing bidders stand down immediately.
   - **Duplicate Messages:** Ignored via `(sender_id, message_id, sequence_number)` deduplication (`ADR-007`).
   - **Stale Claims & Bids:** Bids/claims older than `expires_at_tick` are rejected; unconfirmed claims expire automatically if `TaskAccept` is not renewed/started.
   - **Task Ownership & Anti-Churn:** Once `accepted`/`in_progress`, a task is locked to its owner and **not** re-bid for minor cost fluctuations (`FR-030`), unless a higher-priority preemption rule or owner failure/timeout explicitly triggers release.
   - **Robot Failures & Task Reassignment:** If an owner broadcasts `failed`/`low_battery`, misses heartbeats past `health_timeout_ticks`, or reports `no_path` (`blocked`), peers mark its ownership expired and re-open the task to a fresh decentralized bid round (`FR-029`, `FR-038`).

### Critical Partition & Safety-vs-Availability Policy

- **Honest Guarantee Boundary:** Under an arbitrary network partition separating Robot A and Robot B (where messages between partitions are dropped), **strictly exclusive task ownership CANNOT be mathematically guaranteed across disconnected partitions without a global quorum or central lock**. Two partitioned sub-fleets could independently observe the same unallocated task and bid for it.
- **Conservative Safety-Over-Availability Policy (Chosen Trade-off):**
  1. **Pause New Task Claims on Unverified Membership:** When an agent detects peer membership/connectivity loss past heartbeat timeout (i.e., its verified reachable peer count falls below required partition-safety confidence or active heartbeat silence indicates a partition), the agent **pauses claiming new unassigned tasks** rather than risking dual-ownership split-brain.
  2. **Preserve Local Safety for Existing Robots:** Robots already holding or executing tasks retain full local collision avoidance, dynamic obstacle rerouting, and conservative shared-zone halting (`FR-037`, `ADR-005`)—partition pause applies only to **new task acquisition**, never compromising movement safety.
  3. **Deterministic Reconcile on Partition Heal:** If a race still occurred immediately before partition detection caused dual ownership, upon reconnection peers exchange active ownership state; deterministic tie-breaking (`earliest_confirm_tick`, then `lowest_bid_score`, then ascending `robot_id`) selects one canonical owner while the duplicate claimant releases its copy cleanly (or cancels/re-queues if pickup has not yet started).

## 6. Detailed Rationale

Peer Bid-and-Claim achieves cost-effective multi-robot dispatch (`FR-027`) without introducing a central scheduler or heavy Raft state machines. Being honest about CAP/FLP partition limits—and explicitly pairing Bid-and-Claim with a conservative pause on new claims when peer connectivity is unverified—prevents hidden split-brain bugs while keeping local robot safety intact.

## 7. Positive Consequences

- Zero central task allocator; satisfies `ROADMAP.md` Phase 7 exit criteria cleanly.
- Incorporates distance/ETA, battery, workload, and priority into local decisions.
- Transparent, verifiable behaviour during network partitions and robot crashes.

## 8. Negative Consequences

- `W`-tick bidding window adds small assignment latency compared to instant greedy claiming.
- Under the conservative partition policy, isolated robots wait to claim new tasks until peer connectivity is verified (trading availability of new task dispatch for ownership safety).

## 9. Risks and Mitigations

| Risk | Mitigation |
|------|------------|
| Dropped `TaskAccept` causes another robot to think task is still free | Owner periodically includes active `task_id` in P2P state heartbeats (`ADR-006`/`007`); unclaimed expiry re-opens cleanly if owner actually died |
| Task churn if costs fluctuate slightly | Lock ownership once accepted unless failure, timeout, unreachable route, or explicit priority preemption occurs (`FR-030`) |
| Split-brain double-pickup during abrupt partition | Conservative claim-pause on heartbeat loss + deterministic reconcile on heal (`Section 5`) |

## 10. Implementation Implications

- Implement `BidAndClaimAllocator` inside each agent's coordination module in Phase 7 (`7.2`–`7.7`).
- Add partition-detection flag from P2P heartbeat monitor (`5.7`) gating new task bids (`7.5`).

## 11. Verification Strategy

- Phase 7 tests (`7.8`): simultaneous bid tie-breaking, duplicate message filtering, owner crash & task reassignment, anti-churn stability, and explicit **network-partition test** verifying isolated robots pause new task claims and reconcile deterministically without collisions upon heal.

## 12. References

- [ROADMAP.md](../../ROADMAP.md) — Phase 7 (`7.1`–`7.8`) & `9.4`
- [PRODUCT_SPEC.md](../PRODUCT_SPEC.md) — `FR-026`–`FR-030`, `FR-038`, `FR-039`
- [ARCHITECTURE.md](../ARCHITECTURE.md) — Sections 2.F, 7 (Flows 4 & 8), 8

## 13. Related ADRs

- [ADR-004](ADR-004-simulation-time-and-scheduling.md) (Simulation Time and Tick Scheduling)
- [ADR-006](ADR-006-p2p-transport.md) (P2P Transport Selection)
- [ADR-007](ADR-007-message-serialization.md) (Message Serialization)
