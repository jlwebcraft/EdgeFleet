# EdgeFleet Independent Robot-Agent Abstraction (`RobotAgent`)

This document describes the Phase 3 **Roadmap items `3.1`–`3.7`** robot-agent abstraction, local perception, local intent, versioned local state snapshots, local decision policies, and multi-agent isolation verification implemented in [`src/edgefleet/agents/`](../src/edgefleet/agents/) and [`tests/agents/test_multi_agent_isolation.py`](../tests/agents/test_multi_agent_isolation.py).

---

## 1. Role and Responsibility of `RobotAgent`

`RobotAgent` represents an individual autonomous mobile robot's local decision-making unit. Each instance owns:

- A unique [`RobotId`](../src/edgefleet/domain/identifiers.py) matching its local state.
- Its own Pydantic-validated, immutable [`RobotState`](../src/edgefleet/domain/robot.py) copy, updated monotonically via `update_local_state(...)`.
- A private [`PeerStateCache`](LOCAL_STATE_SNAPSHOTS.md) and assembled [`LocalStateSnapshot`](LOCAL_STATE_SNAPSHOTS.md) (`agent.local_state_snapshot`, `agent.peer_states`) fed deterministically via `observe_perception(...)`.
- A [`PerceptionConfig`](../src/edgefleet/agents/perception.py) governing how `RobotAgent.perceive(snapshot)` builds a local `LocalPerception` view (documented in [LOCAL_PERCEPTION.md](LOCAL_PERCEPTION.md)).
- An optional, isolated [`LocalIntent`](LOCAL_INTENT.md) (`agent.local_intent`, managed via `set_local_intent(...)` and `clear_local_intent()`).
- A local [`AgentDecisionPolicy`](../src/edgefleet/agents/robot.py) responsible for choosing one proposed action and zero or more outbound peer messages per logical simulation tick.

`RobotAgent` maintains **no** references to sibling `RobotAgent` instances and holds **no** internal reference to `SimulationEngine` (`ADR-009`).

---

## 2. Relationship to `AgentCycleParticipant`

[`SimulationEngine`](../src/edgefleet/simulation/engine.py) executes Stage 3 (`SimulationStage.AGENT_DECISIONS`) through the [`AgentCycleParticipant`](../src/edgefleet/simulation/engine.py) protocol:

- `@property def robot_id(self) -> RobotId`
- `def decide(self, snapshot: WorldSnapshot, inbox: tuple[DeliveredMessage, ...]) -> AgentDecisionOutput`

`RobotAgent` implements `AgentCycleParticipant` directly without creating a competing engine-agent contract. Multiple `RobotAgent` instances can be supplied to `SimulationEngine(..., agents=[...])`, where Stage 3 invokes them deterministically in ascending `RobotId` order against the frozen pre-step `WorldSnapshot`.

---

## 3. Local State Ownership and Isolation

- On initialization (`RobotAgent(initial_state)` or `RobotAgent.from_definition(definition, ...)`), `RobotAgent` constructs an isolated, freshly validated `RobotState` via `RobotState.model_validate(initial_state.model_dump())` (never `model_copy(update=...)`).
- Passing the same `RobotState` object to two `RobotAgent` constructors produces two independent `local_state` instances (`agent_a.local_state is not agent_b.local_state`).
- Calculating a decision in `decide(...)` is side-effect-free: proposing an action never mutates `local_state`, because an agent proposal is not yet an executed simulation action (`ADR-001`).

---

## 4. Decision-Policy Boundary (`AgentDecisionPolicy`)

`AgentDecisionPolicy` defines a single method:

```python
def select_decision(
    self,
    *,
    local_state: RobotState,
    perception: LocalPerception,
    local_intent: LocalIntent | None,
    local_state_snapshot: LocalStateSnapshot,
    sim_tick: int,
    inbox: tuple[DeliveredMessage, ...],
) -> AgentDecisionOutput: ...
```

When `RobotAgent.decide(snapshot, inbox)` runs, it constructs a local [`LocalPerception`](LOCAL_PERCEPTION.md) from `snapshot`, atomically ingests nearby peer observations into [`LocalStateSnapshot`](LOCAL_STATE_SNAPSHOTS.md), extracts `snapshot.sim_tick`, and forwards **only**:
1. Its own `local_state` (`RobotState`)
2. Its own immutable `perception` (`LocalPerception`)
3. Its own optional immutable `local_intent` (`LocalIntent | None`)
4. Its own immutable versioned `local_state_snapshot` (`LocalStateSnapshot`)
5. The current logical `sim_tick` (`int`)
6. Its own delivered `inbox` (`tuple[DeliveredMessage, ...]`)

Policies never receive the complete `WorldSnapshot` or references to sibling agent instances. Before returning to the engine, `RobotAgent` verifies that the policy output is a valid `AgentDecisionOutput`, matches `self.robot_id` and `sim_tick`, and emits only outbound `MessageEnvelope` instances whose `sender_id` and `sim_tick` match the agent and tick (`AgentDecisionError` is raised on mismatch, invalid type, or policy failure).

---

## 5. Built-In Local Decision Policies (`DefaultWaitPolicy` and `LocalIntentProposalPolicy`)

### `DefaultWaitPolicy`

When no custom policy is supplied, `RobotAgent` defaults to `DefaultWaitPolicy`. At every tick `t`, `DefaultWaitPolicy` deterministically emits:

- `ProposedAction(robot_id=local_state.robot_id, sim_tick=sim_tick, direction=MovementDirection.WAIT, target_cell=local_state.position)`
- `outbound_messages=()`

It does not invent a destination, move the robot, construct a path, assign a task, or fabricate peer messages.

### `LocalIntentProposalPolicy` (`policies.py`)

When an agent should act on an already-established local intention without invoking any central fleet planner, it can be configured with [`LocalIntentProposalPolicy`](../src/edgefleet/agents/policies.py):

- Consumes strictly the `AgentDecisionPolicy` local inputs (`local_state`, `perception`, `local_intent`, `local_state_snapshot`, `sim_tick`, `inbox`) and never mutates them.
- Rejects a mismatched `local_intent.robot_id != local_state.robot_id` immediately with `AgentDecisionError`.
- Falls back deterministically to stationary `WAIT` at `target_cell=local_state.position` whenever:
  - `local_intent is None`,
  - `local_intent.status is not IntentStatus.ACTIVE`,
  - `local_state.availability is not RobotAvailability.NAVIGATING`, or
  - `local_intent.next_action is None`.
- When `local_intent.status is IntentStatus.ACTIVE`, `local_state.availability is RobotAvailability.NAVIGATING`, and `local_intent.next_action` is set:
  - `MovementDirection.WAIT` emits `WAIT` with `target_cell=local_state.position`.
  - Cardinal steps (`NORTH`, `EAST`, `SOUTH`, `WEST`) emit a directional `ProposedAction` (`target_cell=None`) without inventing a global destination.
- Emits `outbound_messages=()`.

`LocalIntentProposalPolicy` is strictly a stateless **intent-to-proposal adapter**, not a global planner, shortest-path solver (Dijkstra/A*), obstacle avoidance engine, reservation negotiator, or task allocator. Future Phase 4 local path-planning policies can replace or extend it directly behind `AgentDecisionPolicy` without changing `RobotAgent` or `SimulationEngine`.

---

## 6. Decision Authority vs. Simulation Execution Authority

Consistent with [`ARCHITECTURE.md`](ARCHITECTURE.md) Section 2.A, [`ADR-001`](decisions/ADR-001-simulation-execution-model.md), [`ADR-004`](decisions/ADR-004-simulation-time-and-scheduling.md), and [`ADR-009`](decisions/ADR-009-simulation-process-topology.md):

- **Robot Decision Authority (`RobotAgent`):** Owns local robot state, runs an isolated deterministic Stage 3 cycle, and proposes an action plus outbound messages.
- **Simulation Execution Authority (`SimulationEngine`):** Owns the logical simulation clock, Stage 2 causal message delivery, Stage 4 simultaneous invariant validation across all submitted proposals, Stage 5 atomic world-state application, and Stage 6 event emission.

`RobotAgent` cannot directly mutate authoritative world occupancy or bypass Stage 4 validation.

---

## 7. Verified Multi-Agent Isolation (Roadmap `3.7`)

Multi-agent tests in [`tests/agents/test_multi_agent_isolation.py`](../tests/agents/test_multi_agent_isolation.py) explicitly prove that three or more independent `RobotAgent` instances operate concurrently over shared frozen snapshots without cross-agent state leakage:

- **Per-agent local state ownership:** Each agent constructs and stores its own Pydantic-reconstructed `RobotState` copy; calling `update_local_state()` for one robot updates only that robot's state, version, and tick while sibling states remain unchanged and foreign-robot updates raise `StateVersionError`.
- **Per-agent intent ownership:** `set_local_intent()` and `clear_local_intent()` construct isolated immutable `LocalIntent` copies per agent without mutating prior snapshots or sibling agents' intents, rejecting mismatched `RobotId` owners.
- **Per-agent peer-cache ownership:** Running `perceive()` and `observe_perception()` on Agent A populates only Agent A's `peer_states` without altering sibling agents' `peer_states`.
- **Per-agent local snapshot ownership:** Each agent's `local_state_snapshot` remains an independent immutable instance bound exclusively to that agent's `RobotId`, local state, and private peer cache.
- **Independent, order-invariant decision cycles:** Evaluating three agents configured with heterogeneous policies (`LocalIntentProposalPolicy`, `DefaultWaitPolicy`) and distinct intents over the same frozen `WorldSnapshot` in permutations (`A, B, C` vs. `C, A, B`) produces identical per-agent `ProposedAction` and `outbound_messages` outputs tied strictly to each agent's `RobotId` and `sim_tick` without mutating any local or sibling state.

This establishes Phase 3 agent-local autonomy under `RobotDecisionAuthority`, cleanly separate from `SimulationEngine` Stage 4/5 execution authority.

---

## 8. Scope Boundaries and Deferred Functionality

Tasks `3.1`–`3.7` complete Phase 3 (`RobotAgent`, `AgentDecisionPolicy`, `LocalPerception`, `LocalIntent`, `LocalStateSnapshot`, validated `RobotAvailability` lifecycle transitions, `LocalIntentProposalPolicy`, and multi-agent isolation verification). The following capabilities remain deliberately deferred to their dedicated milestones:

- **Phase 4:** Grid graph, Dijkstra/A* path planning, route validation, and dynamic replanning.
- **Phase 5:** Direct P2P transport, network fault simulation, and peer state/intent exchange.
- **Phase 6:** Predictive collision avoidance, reservation tables, peer negotiation, and deadlock resolution.
- **Phase 7:** Decentralized task announcement, bidding/claiming, and majority-quorum ownership.

The existing Phase 2 bootstrap runner ([`RUNNER_CLI.md`](RUNNER_CLI.md)) remains unchanged and continues to report truthful Phase 2 bootstrap status flags (`autonomous_agents_active=false`).

---

## 9. Extension Path for Future Phases

Subsequent phases extend `RobotAgent` strictly through its local boundaries without changing `SimulationEngine`'s Stage 3 contract:

- **3.2–3.5:** Enrich agent-owned local perception, intent, versioned snapshots, and validated availability lifecycle updates applied across authoritative state snapshots (`RobotAgent.update_local_state()` preserves monotonic version ingestion even when intermediate availability transitions were skipped).
- **Phase 4–7:** Inject local path-planning, peer-negotiation, reservation-checking, and task-claiming policies conforming to `AgentDecisionPolicy`, producing directional `ProposedAction` steps and P2P `MessageEnvelope` broadcasts.
