# EdgeFleet Versioned Local State Snapshots and Freshness Detection

This document describes the Phase 3 **Roadmap item `3.4`** versioned snapshot models, freshness rules, and peer-state cache implemented in [`src/edgefleet/agents/state.py`](../src/edgefleet/agents/state.py) and integrated into [`RobotAgent`](ROBOT_AGENTS.md).

---

## 1. Purpose of Versioned Local State Snapshots

To coordinate without a centralized coordinator (`ADR-009`) and prepare for future direct peer-to-peer exchanges (Phase `5`), each [`RobotAgent`](../src/edgefleet/agents/robot.py) maintains its own immutable, version-aware view of itself and known peers so that newer, duplicate, stale, and contradictory robot state observations are handled deterministically (`ADR-001`, `ADR-004`).

---

## 2. `RobotState`, `PerceivedRobot`, `PeerStateSnapshot`, and `LocalStateSnapshot`

- **`RobotState` (`src/edgefleet/domain/robot.py`):** Authoritative frozen state of an agent itself, including `state_version: StrictInt >= 0` and `updated_at_tick: SimulationTick`. Existing Phase 2 helpers (`build_updated_robot_state()` and `RuntimeWorldSnapshot.apply_task_transitions()`) monotonically increment `state_version` on state changes.
- **`PerceivedRobot` (`src/edgefleet/agents/perception.py`):** Minimal immutable peer robot observation inside `LocalPerception`, preserving the peer's `state_version` and `updated_at_tick`.
- **`PeerStateSnapshot` (`src/edgefleet/agents/state.py`):** Pairs an immutable `PerceivedRobot` (`state`) with `observed_at_tick: SimulationTick`, enforcing `state.updated_at_tick <= observed_at_tick`.
- **`LocalStateSnapshot` (`src/edgefleet/agents/state.py`):** Immutable agent-local state assembly containing `robot_id`, enclosing `sim_tick`, `local_state: RobotState`, and canonically sorted `peer_states: tuple[PeerStateSnapshot, ...]`.

---

## 3. `state_version` Semantics

`RobotState.state_version` is a strict non-negative integer incremented whenever a robot's authoritative state transitions. `LocalStateSnapshot` and `PeerStateCache` reuse `RobotState.state_version` and `PerceivedRobot.state_version` directly without introducing redundant version numbers. `state_version` stays strictly separate from `LocalIntent.intent_version`, `TaskState.ownership_epoch`, and future P2P `MessageEnvelope.sequence_number`.

---

## 4. `updated_at_tick` Semantics

`updated_at_tick` records the logical `SimulationTick` at which the robot's own state last changed. Multiple sequential updates within the same logical tick may increment `state_version` while leaving `updated_at_tick` equal (`state_version` strictly greater, `updated_at_tick >= previous`).

---

## 5. `observed_at_tick` Semantics

`observed_at_tick` records the observing agent's logical `SimulationTick` when that agent observed or confirmed the `PeerStateSnapshot`. It is **not** a replacement for `state.updated_at_tick`: an unchanged duplicate observation may advance `observed_at_tick` cleanly without artificially altering the peer's source `state_version` or `updated_at_tick`.

---

## 6. Version Comparison Rules

Both `PeerStateCache` and `RobotAgent.update_local_state(state)` evaluate incoming updates using `classify_versioned_state_update(...)`:

1. **First observation (peers):** Accepted with `StateFreshnessStatus.ACCEPTED`.
2. **`incoming_version > current_version`:** Requires `incoming_updated_at_tick >= current_updated_at_tick` (and for peers, `observed_at_tick >= previous_observed_at_tick` and `updated_at_tick <= observed_at_tick`). Replaces stored state and returns `ACCEPTED`.
3. **`incoming_version == current_version`:**
   - Identical source payload -> returns `StateFreshnessStatus.DUPLICATE` without altering stored source state (`PeerStateCache` advances `observed_at_tick` when observed at a later tick).
   - Differing source payload or `updated_at_tick` -> raises `StateVersionError`.
4. **`incoming_version < current_version`:** Classified as `StateFreshnessStatus.STALE` without overwriting stored state.

---

## 7. `ACCEPTED`, `DUPLICATE`, and `STALE` Outcomes

`StateFreshnessStatus` provides typed enum classifications (`ACCEPTED`, `DUPLICATE`, `STALE`) returned deterministically by `PeerStateCache.ingest()`, `RobotAgent.observe_perception()`, and `RobotAgent.update_local_state()`.

---

## 8. Contradictory State Handling

Contradictions—equal `state_version` with differing position, health, battery, availability, task, path, or `updated_at_tick`, higher `state_version` with regressive `updated_at_tick`, regressive `observed_at_tick`, foreign `robot_id`, self in peer cache, or malformed input—always raise `StateVersionError` explicitly without overwriting or mutating prior accepted state.

---

## 9. Peer-State Cache Ownership and Isolation

Each `RobotAgent` creates its own private `PeerStateCache(owner_id=self._robot_id)`. The internal lookup table is never exposed mutably, no module-level global caches exist, and accepted inputs are reconstructed via Pydantic validation so multiple agents never share mutable or caller-owned state objects.

---

## 10. Snapshot Assembly & Atomic Cycle Ingestion

`RobotAgent` maintains `agent.local_state_snapshot` (always enforcing `local_state.updated_at_tick <= sim_tick`, `peer.state.updated_at_tick <= peer.observed_at_tick <= sim_tick`, unique peer IDs excluding self, and ascending `RobotId` ordering).

- `agent.update_local_state(state)` validates the candidate and constructs the replacement `LocalStateSnapshot` before committing.
- `agent.observe_perception(perception)` verifies ownership and monotonic `sim_tick >= _snapshot_tick`, stages all peer ingestions and assembles the replacement `LocalStateSnapshot`, and commits atomically only after full validation succeeds.

---

## 11. Decision-Policy Integration

`RobotAgent.decide(snapshot, inbox)` runs `perceive(snapshot)` -> atomic `observe_perception(perception)` -> delegates `(local_state, perception, local_intent, local_state_snapshot, sim_tick, inbox)` to `AgentDecisionPolicy.select_decision(...)`. `StateVersionError` is wrapped cleanly into `AgentDecisionError` with robot and tick context. `DefaultWaitPolicy` leaves state snapshots untouched and keeps returning stationary `WAIT`.

---

## 12. Deterministic Ordering and Serialization

Both `PeerStateSnapshot.to_canonical_json()` and `LocalStateSnapshot.to_canonical_json()` emit sorted-key JSON representations (`json.dumps(self.model_dump(mode="json"), sort_keys=True, indent=indent)`) with canonical ascending `RobotId` peer ordering, zero wall-clock timestamps, and zero random identifiers.

---

## 13. Retaining Out-of-Range Peers

When a previously observed peer leaves the current Manhattan perception radius ([`LOCAL_PERCEPTION.md`](LOCAL_PERCEPTION.md)), `PeerStateCache` retains its latest accepted `PeerStateSnapshot` rather than silently deleting it. Spatial absence from a bounded perception radius does not prove robot failure or disconnection; keeping `observed_at_tick` enables explicit TTL handling in later phases.

---

## 14. Deferred Functionality

Task `3.4` establishes local state versioning and freshness detection only, deferring:
- **3.5–3.7:** Robot availability lifecycle transitions, autonomous non-central-planner decision cycles, and full multi-agent isolation suites.
- **Phase 4–7 & 9:** Path planning, QUIC/P2P network transport, message sequence-number reconciliation, TTL-based peer expiry, heartbeats/timeouts, packet fault simulation, reservations/deadlock recovery, and decentralized task allocation.
