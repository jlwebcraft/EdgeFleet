# ADR-010: Benchmark Methodology

- **ADR Number:** ADR-010
- **Title:** Benchmark Methodology
- **Status:** Accepted
- **Date:** 2026-12-13

---

## 1. Context

EdgeFleet's core SIH26123 evaluation claims require comparing EdgeFleet decentralized coordination against a traditional **Stop-and-Wait** baseline to validate:
1. **Zero inter-robot collisions** across the defined evaluation suite, and
2. **At least 20% reduction in total task completion time** against Stop-and-Wait on comparable workloads ([ROADMAP.md](../../ROADMAP.md) Section 0 & Phase 12, [PRODUCT_SPEC.md](../PRODUCT_SPEC.md) Section 9).

Without a rigorous, pre-committed methodology, benchmarks risk unfair baseline handicaps, cherry-picked maps, or non-reproducible results.

## 2. Problem Statement

How should EdgeFleet benchmark Stop-and-Wait versus EdgeFleet decentralized coordination so that all reported metrics are fair, seed-reproducible, statistically grounded, and implementable on the planned deterministic simulator?

## 3. Decision Drivers

- **Strict fairness:** Both systems must execute inside the same `SimulationEngine` (`ADR-001`, `ADR-004`) under identical maps, robot counts, initial poses, tasks, obstacles, fault schedules, and seeds.
- **No cherry-picking:** Fixed scenario suite and predetermined seed schedule reported in full (including failures or missed targets).
- **Smoke vs. Final distinction:** Fast smoke tests for CI/dev vs. statistically meaningful multi-seed final evaluation runs.
- **Honest accounting:** Timeouts, deadlocks, and incomplete tasks must never be hidden or scored as completed.

## 4. Alternatives Considered

### Option A: Paired Multi-Seed Suite on Identical Deterministic Simulator
- **Summary:** Both Stop-and-Wait and EdgeFleet run on the exact same `SimulationEngine` (`ADR-001`–`ADR-004`) across a standardized scenario matrix (`light`, `normal`, `heavy`, narrow aisles, intersections, blocked aisles, urgent tasks, network stress) with fixed seed lists, recording per-run and aggregate statistics.
- **Pros:** Paired seed-for-seed comparability eliminates environmental variance; directly verifies targets honestly; lightweight enough to run deterministically in Python.
- **Cons:** Requires carefully specifying fair Stop-and-Wait rules so the baseline is neither artificially crippled nor given hidden global omniscient advantages.

### Option B: Ad-Hoc Single-Run Demo Comparisons
- **Summary:** Run one hand-tuned scenario once before demo day.
- **Pros:** Minimal setup.
- **Cons:** Scientifically invalid, vulnerable to seed luck, fails `ROADMAP.md` `12.7` ("Run repeated trials with multiple seeds and report sample counts and variability").

## 5. Decision

Adopt a **Paired Multi-Seed Evaluation Methodology** implemented atop the deterministic simulator (`ADR-001`–`ADR-004`):

1. **Fair Stop-and-Wait Baseline Definition (`12.1`):**
   - Stop-and-Wait uses the same 4-connected grid (`ADR-002`), single-cell footprint (`ADR-003`), task definitions, and speed (`1` cell/tick).
   - **Baseline Rules:** Robots plan paths with the same A* planner (`ADR-002`) and claim tasks via simple sequential/nearest-idle dispatch without predictive time-window pipelining or dynamic corridor reservation negotiation: when a robot detects another robot occupying or entering the immediate next cell/zone ahead, it halts (`WAIT`) until that cell/zone clears completely before proceeding (plus deterministic local deadlock backoff if needed so the baseline is fair and functional).
2. **Paired Identical Experimental Inputs (`12.2`):**
   - For every `(scenario, fleet_size, seed)`, Stop-and-Wait and EdgeFleet receive identical warehouse map, static obstacles, initial robot positions & battery, task arrival schedule & pickup/drop-off pairs, dynamic obstacles, fault schedule, and PRNG seed.
3. **Standardized Benchmark Scenarios (`12.4`–`12.6`):**
   - **Traffic intensity:** Light, Normal, Heavy workloads across `3–4`, `10`, and `25+` robots (where practical).
   - **Topological stress:** Narrow single-lane aisles, multi-way intersections, head-on swaps.
   - **Operational & fault stress:** Dynamic blocked aisles, urgent priority tasks, uneven workloads, simulated robot failure, and P2P network stress (latency, jitter, packet loss, duplication, temporary disconnection).
4. **Random Seed Strategy & Repeated Runs:**
   - **Development Smoke Tests:** `1–2` fixed seeds (`e.g., [101, 102]`) with shorter horizons for rapid regression checks during development/CI.
   - **Final Evaluation Suite:** Minimum **`N = 10` independent predetermined seeds** per scenario configuration (e.g., seeds `1001..1010`), fixed *before* final tuning to prevent cherry-picking.
5. **Termination Criteria, Timeouts & Incomplete Tasks:**
   - A run terminates when **(a)** all scheduled tasks reach terminal state (`completed`), OR **(b)** the simulation reaches `max_ticks` timeout (`T_max`, explicitly sized per scenario).
   - **Incomplete Task Handling:** Any run hitting `T_max` with unfinished tasks, or leaving an unresolved deadlock, is explicitly flagged (`completed_all_tasks = False`, `incomplete_task_count > 0`) and excluded from misleading "100% completion speedup" claims—its actual completion rate and `T_max` must be reported transparently.
6. **Defined Metrics & Formulas (`12.3`):**
   - **Collision Count:** Total vertex + edge-swap + obstacle invariant violations detected by `SimulationEngine` Stage 4 (`ADR-003`).
   - **Deadlock Count:** Total wait-for cycle/gridlock events detected during the run (reporting `resolved_deadlocks` and `unresolved_deadlocks`).
   - **Total Task Completion Time (`T_total`):** Tick at which the final scheduled task completes (or `T_max` if timed out, flagged incomplete).
   - **Throughput:** `completed_tasks / (T_total * tick_duration_s / 3600)` (tasks per simulated hour, plus raw tasks per `1,000` ticks).
   - **Waiting Time:** Mean ticks spent in `WAIT` / `blocked` while assigned an active task (`total_active_wait_ticks / completed_tasks`, and per-robot mean).
   - **Robot Utilization:** `active_execution_ticks / (num_robots * T_total) * 100%`.
   - **Distance Travelled:** Sum of non-`WAIT` cardinal steps (`1` cell each) across all robots.
   - **20% Completion-Time Improvement Evaluation:**
     Computed per matched `(scenario, fleet_size, seed)` pair where both runs complete all tasks (and aggregated across all seeds):
     `Reduction (%) = ((T_baseline - T_edgefleet) / T_baseline) * 100`
     Target is met for a workload only if aggregate mean/median reduction `>= 20.0%` AND paired `Collision count == 0`.
7. **Statistical Reporting:**
   - Export machine-readable JSON/CSV per-trial records (`12.11`) and report sample size (`n`), mean, standard deviation, median, interquartile range (IQR), min/max, and completion rate in `docs/EVALUATION.md` (`12.12`).

## 6. Detailed Rationale

Evaluating paired seeds on the identical `SimulationEngine` eliminates external bias and makes every comparison strictly reproducible (`FR-046`–`FR-048`, `NFR-009`). Separating smoke runs from `N = 10` predetermined evaluation seeds prevents overfitting and cherry-picking, while explicit timeout and incomplete-task rules guarantee honest reporting if any stress scenario misses targets.

## 7. Positive Consequences

- Directly implementable using `ADR-001`–`ADR-009` simulator primitives.
- Provides statistically defensible evidence for Smart India Hackathon 2026 evaluation.
- Prevents inflated metrics from stalled/incomplete baseline or EdgeFleet runs.

## 8. Negative Consequences

- Running `N = 10` seeds across all scenarios and `25+` robot fleets requires noticeable batch compute time (mitigated by headless fixed-tick execution without wall-clock sleeps).

## 9. Risks and Mitigations

| Risk | Mitigation |
|------|------------|
| Stop-and-Wait deadlocks frequently on head-on narrow aisles, timing out at `T_max` | Document fair deadlock backoff for Stop-and-Wait and report completion rate alongside completion time honestly |
| Metric formulas drift between dashboard and CLI exporter | Implement one shared `MetricsCalculator` module consumed by both benchmark exporter (`12.11`) and backend (`10.8`) |

## 10. Implementation Implications

- Implement `BenchmarkRunner`, `StopAndWaitCoordinator`, and `MetricsCalculator` in Phase 12 (`12.1`–`12.12`).
- Store per-seed raw outputs and generate `docs/EVALUATION.md` exclusively from actual measured runs (no fabricated results).

## 11. Verification Strategy

- Unit tests on `MetricsCalculator` using synthetic deterministic traces with known exact collision, wait, utilization, and reduction values.
- Re-running any benchmark seed must reproduce identical metric outputs (`NFR-003`).

## 12. References

- [ROADMAP.md](../../ROADMAP.md) — Section 0 & Phase 12 (`12.1`–`12.12`)
- [PRODUCT_SPEC.md](../PRODUCT_SPEC.md) — Section 9 (`FR-046`–`FR-048`)
- [ARCHITECTURE.md](../ARCHITECTURE.md) — Flow 11

## 13. Related ADRs

- [ADR-001](ADR-001-simulation-execution-model.md) (Simulation Execution Model)
- [ADR-002](ADR-002-grid-coordinates-and-movement.md) (Grid Coordinates and Movement)
- [ADR-003](ADR-003-robot-footprint-and-collision.md) (Robot Footprint and Collision Semantics)
- [ADR-004](ADR-004-simulation-time-and-scheduling.md) (Simulation Time and Tick Scheduling)

---

## 14. Audit Amendment (2026-12-13) — Paired Formula, Aggregate Statistic, and Failure Outcome Rules

The accepted decision (**Paired Multi-Seed Stop-and-Wait vs. EdgeFleet Evaluation**) is **retained**, with the following explicit statistical and edge-case rules:

### A. Primary Paired Formula and Aggregate Statistic
- For each matched scenario and predetermined seed $i \in \{1, \dots, N\}$, define $T_{\text{baseline}, i}$ and $T_{\text{EdgeFleet}, i}$ as the total task completion times when both runs complete all scheduled tasks with zero collisions.
- **Per-seed completion-time reduction:**
  $$R_i = \frac{T_{\text{baseline}, i} - T_{\text{EdgeFleet}, i}}{T_{\text{baseline}, i}} \times 100\%$$
- **Primary aggregate statistic:** The **median of paired per-seed reductions** $\text{median}(R_1, \dots, R_N)$ across all valid paired runs is the primary metric for evaluating the `>= 20%` completion-time target (selected for robustness against skewed outlier seeds). Arithmetic mean, standard deviation, interquartile range (IQR), minimum, maximum, and full completion rates must be reported alongside it. Paired and unpaired runs must never be mixed inside $R_i$ calculations.

### B. Mandatory Outcome Rules for All Seven Execution Cases

| Case | Outcome Classification | Reporting & Target Evaluation Rule |
|------|------------------------|------------------------------------|
| 1. **Baseline completes, EdgeFleet completes** (`collision == 0`, $T_{\text{baseline}, i} > 0$) | Valid paired run | Compute $R_i$ and include in paired aggregate statistics |
| 2. **Baseline completes, EdgeFleet times out ($T_{\max}$)** | **EdgeFleet FAILS workload** | Incomplete workload is never a performance improvement; do not compute a positive $R_i$; count in EdgeFleet failure/timeout rate |
| 3. **EdgeFleet completes, Baseline times out ($T_{\max}$)** | **Baseline failed to complete within $T_{\max}$** | Report EdgeFleet completion success vs. Baseline timeout rate separately; do **not** fabricate $T_{\text{baseline}, i} = T_{\max}$ to inflate numeric $R_i$ |
| 4. **Both time out ($T_{\max}$)** | **Both FAIL workload** | Record incomplete task counts and $T_{\max}$ transparently; exclude from numeric $R_i$ |
| 5. **Zero baseline completion time ($T_{\text{baseline}, i} = 0$)** | Invalid / degenerate scenario | Reject scenario definition as malformed (zero-work workload cannot evaluate speedup) |
| 6. **Invalid or interrupted run** | Invalid run | Mark `INVALID` with error reason and preserve in evaluation records; never silently drop or include in $R_i$ |
| 7. **Collision occurs in either run (`collision_count > 0`)** | **Safety target FAILS** | Even if EdgeFleet finishes faster, a run with any collision fails the safety gate and is flagged as a failure in evaluation reporting |

### C. Sample-Size Qualification (`N = 10`)
- `N = 10` predetermined seeds per scenario configuration is the **chosen initial evaluation sample size** for reproducible hackathon benchmarking—it is **not** proof of general statistical significance. Evaluation reports (`docs/EVALUATION.md`) must explicitly state `n = 10`, report all incomplete/failing runs without cherry-picking, and present sample variability honestly.

---

## 15. Audit Amendment #2 (2026-12-13) — Strict 10-Pair Acceptance Gate & Edge-Case Matrix

This amendment clarifies and tightens Section 14.A/B so there is zero ambiguity about subset reporting:

1. **Valid Paired Sample Definition:** A `(Stop-and-Wait, EdgeFleet)` pair for predetermined seed $i \in \{1, \dots, 10\}$ is **valid** if and only if:
   - Both systems start with equivalent initial conditions;
   - Both systems execute the exact same workload;
   - Both systems complete the required workload (`completed_all_tasks == True`); and
   - Neither run was interrupted by an external infrastructure failure.
   A run in which either system times out is **not** a valid completion-time pair.
2. **Strict All-10-Pairs Acceptance Rule for the 20% Target:**
   - For the initial `N = 10` evaluation, the `>= 20%` completion-time reduction target may be claimed as **PASS** **only when all 10 predetermined pairs are valid** and `median(R_1, ..., R_10) >= 20%` (with `Collision count == 0` across the defined safety suite).
   - Calculating the primary aggregate statistic over an undisclosed subset of successful runs is prohibited. If **any** of the 10 algorithm runs times out or fails: preserve the result, report it as a failure/incomplete run, disclose completion rates separately, do **not** substitute `T_max` for missing completion times, do **not** silently drop it, and **do NOT claim the 20% target has passed**.
   - **External Infrastructure Interruptions:** An externally interrupted run (e.g., host crash/CI runner kill unrelated to algorithm logic) may be re-executed using the **same predetermined seed**, provided the invalid attempt and failure reason remain documented in the run log.
3. **Complete Acceptance Gates:** Zero collisions across the defined safety suite (any collision fails safety independently of speedup), deadlock statistics reported (`resolved` and `unresolved`), all 10 paired runs completed for target pass, incomplete workloads never counted as successful, mean, median, standard deviation, and IQR reported, and completion rates disclosed.
4. **Seven Edge-Case Rules (Preserving Honest Outcomes):**
   - *(1) Both complete:* Valid pair; include $R_i$ in `median(R_1..R_10)`.
   - *(2) EdgeFleet times out:* EdgeFleet FAILS workload; 20% target does **not** pass; report completion rate & failure transparently.
   - *(3) Baseline times out:* Baseline failed within $T_{\max}$; report completion-rate advantage separately without fabricating $T_{\text{baseline}, i} = T_{\max}$; numeric `R_i` target cannot pass on incomplete pair.
   - *(4) Both time out:* Both FAIL workload; record incomplete task counts and $T_{\max}$ without computing $R_i$; target does **not** pass.
   - *(5) Zero baseline completion time ($T_{\text{baseline}, i} = 0$):* Reject scenario as invalid/degenerate before evaluation.
   - *(6) External infrastructure interruption:* Mark attempt `INVALID`, document it, and rerun with the same predetermined seed.
   - *(7) Collision in either system:* Safety evaluation FAILS independently of any completion-time improvement.
