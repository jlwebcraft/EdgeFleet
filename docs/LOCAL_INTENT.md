# EdgeFleet Local Robot Intent Representation (`LocalIntent`)

This document describes the Phase 3 **Roadmap item `3.3`** local-intent model and agent integration implemented in [`src/edgefleet/agents/intent.py`](../src/edgefleet/agents/intent.py) and [`src/edgefleet/agents/robot.py`](../src/edgefleet/agents/robot.py).

---

## 1. Purpose of Local Robot Intent

`LocalIntent` records what an individual [`RobotAgent`](ROBOT_AGENTS.md) currently intends to accomplish (its goal cell, planned route, next movement or wait step, priority, intent status, logical timestamps, and revision counter) as an explicit, immutable value owned strictly by that agent (`ADR-001`, `ADR-004`, `ADR-009`).

---

## 2. Robot State vs. Perception vs. Intent vs. Executed Action

- **`RobotState` (`src/edgefleet/domain/robot.py`):** The robot's current pose, footprint, battery, health, availability, and committed path/task reference.
- **`LocalPerception` (`LOCAL_PERCEPTION.md`):** The robot's read-only Manhattan-window view of surrounding map cells, static obstacles, stations, and nearby robots at tick `t`.
- **`LocalIntent` (`src/edgefleet/agents/intent.py`):** What the robot currently aims to do next—a planned objective rather than authoritative world state.
- **`ProposedAction` / Executed Step (`src/edgefleet/simulation/engine.py`):** One tick's concrete Stage 3 proposal submitted to `SimulationEngine` for Stage 4 invariant validation and Stage 5 atomic execution. Holding or proposing a `LocalIntent` never implies that `SimulationEngine` has accepted or executed the intended action.

---

## 3. `LocalIntent` Fields

`LocalIntent` is a frozen Pydantic `BaseModel` (`extra="forbid"`):

| Field | Type | Default / Rule |
|---|---|---|
| `robot_id` | `RobotId` | Required owner robot identifier |
| `goal` | `GridCoord` | Required target grid coordinate |
| `next_action` | `MovementDirection \| None` | Optional next action (`WAIT`, cardinal direction, or `None`) |
| `planned_route` | `Path` | Default empty `Path()`; 4-connected immutable route |
| `priority` | `StrictInt` | Default `0`, strict non-negative integer (`>= 0`) |
| `status` | `IntentStatus` | Default `IntentStatus.PROPOSED` |
| `created_at_tick` | `SimulationTick` | Default `0`, strict non-negative logical tick |
| `updated_at_tick` | `SimulationTick` | Default `0`, requires `updated_at_tick >= created_at_tick` |
| `intent_version` | `StrictInt` | Default `0`, strict non-negative integer |

Validated replacements can be constructed via `LocalIntent.with_updates(...)` (never bypassing Pydantic validation with `model_copy(update=...)`), and deterministic sorted-key JSON via `LocalIntent.to_canonical_json(indent=...)`.

---

## 4. `IntentStatus` Values

`IntentStatus` classifies local intention state separately from `RobotAvailability` and `TaskStatus`:

- `IntentStatus.PROPOSED`: Candidate intention not yet activated.
- `IntentStatus.ACTIVE`: Current active intention being pursued locally.
- `IntentStatus.BLOCKED`: Intention currently blocked locally.
- `IntentStatus.COMPLETED`: Intention reached its intended outcome.
- `IntentStatus.CANCELLED`: Intention withdrawn locally before completion.

---

## 5. Goal and Route Semantics

- `goal` must be a valid `GridCoord`. Because `LocalIntent` is not bound directly to an authoritative `WarehouseMap`, map bounds remain checked against world/map boundaries during perception and Stage 4 validation.
- `planned_route` reuses `edgefleet.domain.navigation.Path` (preserving 4-connected waypoint continuity and finite non-negative `total_cost`).
- Empty `Path()` is valid when no route has been computed yet.
- Whenever `planned_route` is non-empty, its terminal waypoint (`planned_route.goal`) must equal `goal`.

---

## 6. Next-Action Representation

- Uses `MovementDirection` (`NORTH`, `EAST`, `SOUTH`, `WEST`, `WAIT`) or `None`.
- Both `next_action=MovementDirection.WAIT` and `next_action=None` are valid with an empty `Path()`.
- Whenever `planned_route` contains at least two waypoints (`len(waypoints) >= 2`) and `next_action` is not `None`, `waypoints[0].step(next_action)` must equal `waypoints[1]` (`WAIT` matches consecutive identical waypoints; cardinal directions match the corresponding adjacent step).

---

## 7. Priority Convention

Follows [`TaskDefinition.priority`](../src/edgefleet/domain/task.py): `StrictInt >= 0` (`default=0`). Booleans and floating-point values are rejected deterministically.

---

## 8. Simulation Tick Timestamps

Per [`ADR-004`](decisions/ADR-004-simulation-time-and-scheduling.md), `created_at_tick` and `updated_at_tick` use strict non-negative integer `SimulationTick` values with `updated_at_tick >= created_at_tick`. No wall-clock timestamps (`time`, `datetime`) or generated UUIDs exist.

---

## 9. Intent Version Semantics

`intent_version` starts at `0` by default and tracks local revisions of an agent's intent strictly independently from `RobotState.state_version` and `TaskState.ownership_epoch`. Network stale-message detection and remote version reconciliation belong to Roadmap `3.4` and Phase `5`.

---

## 10. `RobotAgent` Ownership and Update Interface

- Newly constructed agents default to `agent.local_intent is None` unless `initial_intent` is explicitly provided to `RobotAgent(...)` or `RobotAgent.from_definition(...)`.
- Both initialization (`initial_intent=...`) and `agent.set_local_intent(intent)` reconstruct and validate an isolated `LocalIntent` instance via `LocalIntent.model_validate(...)`, rejecting intents owned by another `RobotId` with `AgentConfigurationError`.
- `RobotAgent` stores that validated immutable `LocalIntent` instance, and the read-only `agent.local_intent` property returns the agent-owned instance (or `None` when unset).
- Two agents accepting the same input `LocalIntent` object construct and own distinct reconstructed instances (`agent_a.local_intent is not agent_b.local_intent`).
- `agent.set_local_intent(intent)` validates the candidate before swapping, so a failed replacement leaves the previous instance unchanged without mutating it.
- `agent.clear_local_intent()` clears `local_intent` explicitly to `None`.
- `SimulationEngine` does not store or inspect agent `LocalIntent` objects.

---

## 11. Policy Integration

`AgentDecisionPolicy.select_decision(...)` accepts `local_intent: LocalIntent | None` alongside `local_state`, `perception`, `local_state_snapshot`, `sim_tick`, and `inbox`:

- **`DefaultWaitPolicy`:** Preserves stationary `WAIT` at `local_state.position` without reading, inventing, or mutating `local_intent`.
- **`LocalIntentProposalPolicy`:** Translates an `IntentStatus.ACTIVE` local intent belonging to `local_state.robot_id` when `local_state.availability is RobotAvailability.NAVIGATING` and `next_action` is non-`None` into a deterministic `ProposedAction` (`target_cell=local_state.position` for `WAIT`; directional step with `target_cell=None` for cardinals), falling back to stationary `WAIT` otherwise and raising `AgentDecisionError` on mismatched intent ownership. It acts solely within `RobotDecisionAuthority` without path planning, global conflict resolution, or mutation of `local_intent`; `SimulationEngine`'s Stage 4 `ProposalValidator` retains execution validation authority. Future Phase 4 route-planning policies will plug into the same `AgentDecisionPolicy` contract.

---

## 12. Determinism and Isolation

`LocalIntent` is deeply immutable (`frozen=True`), contains zero random or wall-clock state, serializes canonically with sorted JSON keys (`to_canonical_json()`), and cannot be shared mutably across `RobotAgent` instances.

---

## 13. Deferred Functionality

Roadmap `3.3` establishes intent representation and local ownership only and deliberately defers:
- **3.7:** Full multi-agent isolation verification suites.
- **Phase 4–7 & 9:** Path planning (Dijkstra/A*), P2P intent exchange and fault simulation, reservations/negotiation/collision avoidance/deadlock recovery, decentralized task allocation, and dynamic obstacle recovery.
