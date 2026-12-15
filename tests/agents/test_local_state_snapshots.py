"""Unit tests for PeerStateSnapshot, LocalStateSnapshot, and PeerStateCache (Roadmap 3.4)."""

from __future__ import annotations

import ast
import inspect
import json
from typing import Any, cast

import pytest
from pydantic import ValidationError

from edgefleet.agents import (
    AgentDecisionError,
    CellOccupancyStatus,
    LocalIntent,
    LocalPerception,
    LocalStateSnapshot,
    PeerStateCache,
    PeerStateSnapshot,
    PerceivedCell,
    PerceptionConfig,
    RobotAgent,
    StateFreshnessStatus,
    StateVersionError,
)
from edgefleet.agents import state as state_module
from edgefleet.agents.perception import PerceivedRobot
from edgefleet.domain.geometry import GridCoord, MovementDirection
from edgefleet.domain.identifiers import FrozenJsonMap, MapId, RobotId, TaskId
from edgefleet.domain.navigation import Path
from edgefleet.domain.robot import RobotAvailability, RobotHealthStatus, RobotState
from edgefleet.domain.warehouse import Cell, CellKind, WarehouseMap
from edgefleet.simulation import (
    AgentDecisionOutput,
    DeliveredMessage,
    ProposedAction,
    RuntimeWorldSnapshot,
    WorldSnapshot,
)


def _make_robot_state(
    robot_id: str = "robot-1",
    *,
    x: int = 1,
    y: int = 1,
    state_version: int = 0,
    updated_at_tick: int = 0,
) -> RobotState:
    return RobotState(
        robot_id=RobotId(robot_id),
        position=GridCoord(x=x, y=y),
        battery_level=90.0,
        battery_capacity=100.0,
        health=RobotHealthStatus.HEALTHY,
        availability=RobotAvailability.IDLE,
        current_task_id=None,
        current_path=Path(),
        state_version=state_version,
        updated_at_tick=updated_at_tick,
    )


def _make_perceived_robot(
    robot_id: str = "robot-2",
    *,
    x: int = 2,
    y: int = 1,
    availability: RobotAvailability = RobotAvailability.IDLE,
    health: RobotHealthStatus = RobotHealthStatus.HEALTHY,
    battery_level: float = 85.0,
    battery_capacity: float = 100.0,
    state_version: int = 0,
    updated_at_tick: int = 0,
) -> PerceivedRobot:
    return PerceivedRobot(
        robot_id=RobotId(robot_id),
        position=GridCoord(x=x, y=y),
        availability=availability,
        health=health,
        battery_level=battery_level,
        battery_capacity=battery_capacity,
        state_version=state_version,
        updated_at_tick=updated_at_tick,
    )


def test_peer_state_snapshot_validation_immutability_and_serialization() -> None:
    peer = _make_perceived_robot("robot-2", state_version=2, updated_at_tick=4)
    snap_a = PeerStateSnapshot(state=peer, observed_at_tick=5)
    snap_b = PeerStateSnapshot(state=peer, observed_at_tick=5)

    assert snap_a.state == peer
    assert snap_a.observed_at_tick == 5
    assert snap_a.to_canonical_json() == snap_b.to_canonical_json()
    parsed = json.loads(snap_a.to_canonical_json(indent=None))
    assert list(parsed.keys()) == ["observed_at_tick", "state"]
    assert parsed["state"]["state_version"] == 2
    assert parsed["state"]["updated_at_tick"] == 4

    with pytest.raises(ValidationError):
        cast(Any, snap_a).observed_at_tick = 9

    with pytest.raises(ValidationError):
        PeerStateSnapshot.model_validate(
            {
                "state": peer.model_dump(),
                "observed_at_tick": 5,
                "extra": 1,
            }
        )

    # Source updated_at_tick later than observed_at_tick rejected.
    with pytest.raises(ValidationError, match="cannot exceed observed_at_tick"):
        PeerStateSnapshot(state=peer, observed_at_tick=3)


def test_local_state_snapshot_validation_ordering_and_immutability() -> None:
    local = _make_robot_state("robot-1", state_version=1, updated_at_tick=3)
    peer_c = PeerStateSnapshot(
        state=_make_perceived_robot("robot-3", state_version=1, updated_at_tick=2),
        observed_at_tick=4,
    )
    peer_a = PeerStateSnapshot(
        state=_make_perceived_robot("robot-2", state_version=0, updated_at_tick=1),
        observed_at_tick=3,
    )

    empty_snap = LocalStateSnapshot(robot_id=RobotId("robot-1"), sim_tick=3, local_state=local)
    assert empty_snap.peer_states == ()
    assert empty_snap.peer_ids == ()
    assert empty_snap.find_peer(RobotId("robot-2")) is None

    ordered_snap = LocalStateSnapshot(
        robot_id=RobotId("robot-1"),
        sim_tick=5,
        local_state=local,
        peer_states=(peer_c, peer_a),
    )
    assert ordered_snap.peer_ids == (RobotId("robot-2"), RobotId("robot-3"))
    assert ordered_snap.find_peer(RobotId("robot-2")) == peer_a

    # Immutability & extra-forbid
    with pytest.raises(ValidationError):
        cast(Any, ordered_snap).sim_tick = 99
    with pytest.raises(ValidationError):
        LocalStateSnapshot.model_validate(
            {
                "robot_id": "robot-1",
                "sim_tick": 5,
                "local_state": local.model_dump(),
                "unexpected": True,
            }
        )

    # Observer ID mismatch
    with pytest.raises(ValidationError, match="does not match owning robot_id"):
        LocalStateSnapshot(robot_id=RobotId("robot-other"), sim_tick=5, local_state=local)

    # Self appearing in peer list rejected
    self_peer = PeerStateSnapshot(
        state=_make_perceived_robot("robot-1", state_version=0, updated_at_tick=1),
        observed_at_tick=2,
    )
    with pytest.raises(ValidationError, match="must exclude owner"):
        LocalStateSnapshot(
            robot_id=RobotId("robot-1"),
            sim_tick=5,
            local_state=local,
            peer_states=(self_peer,),
        )

    # Duplicate peer rejected
    with pytest.raises(ValidationError, match="Duplicate peer RobotId"):
        LocalStateSnapshot(
            robot_id=RobotId("robot-1"),
            sim_tick=5,
            local_state=local,
            peer_states=(peer_a, peer_a),
        )

    # Local updated_at_tick later than sim_tick rejected
    with pytest.raises(ValidationError, match="cannot exceed sim_tick"):
        LocalStateSnapshot(robot_id=RobotId("robot-1"), sim_tick=2, local_state=local)

    # Peer observation later than enclosing sim_tick rejected
    with pytest.raises(ValidationError, match="cannot exceed enclosing snapshot sim_tick"):
        LocalStateSnapshot(
            robot_id=RobotId("robot-1"),
            sim_tick=3,
            local_state=local,
            peer_states=(peer_c,),
        )


def test_peer_state_cache_version_comparison_and_contradiction_rules() -> None:
    cache = PeerStateCache(owner_id=RobotId("robot-1"))

    # 1. First observation for unknown peer is ACCEPTED.
    r2_v1_t2 = _make_perceived_robot("robot-2", x=2, y=1, state_version=1, updated_at_tick=2)
    assert cache.ingest(r2_v1_t2, observed_at_tick=2) is StateFreshnessStatus.ACCEPTED
    assert cache.get(RobotId("robot-2")) == PeerStateSnapshot(state=r2_v1_t2, observed_at_tick=2)

    # 2. Higher version in the SAME logical tick is ACCEPTED.
    r2_v2_t2 = _make_perceived_robot(
        "robot-2",
        x=3,
        y=1,
        availability=RobotAvailability.NAVIGATING,
        state_version=2,
        updated_at_tick=2,
    )
    assert cache.ingest(r2_v2_t2, observed_at_tick=2) is StateFreshnessStatus.ACCEPTED
    assert cache.get(RobotId("robot-2")) == PeerStateSnapshot(state=r2_v2_t2, observed_at_tick=2)

    # 3. Higher version at later tick is ACCEPTED.
    r2_v3_t4 = _make_perceived_robot(
        "robot-2",
        x=3,
        y=2,
        availability=RobotAvailability.NAVIGATING,
        state_version=3,
        updated_at_tick=4,
    )
    assert cache.ingest(r2_v3_t4, observed_at_tick=4) is StateFreshnessStatus.ACCEPTED

    # 4. Equal version with identical source state is DUPLICATE (advances observed_at_tick only).
    assert cache.ingest(r2_v3_t4, observed_at_tick=6) is StateFreshnessStatus.DUPLICATE
    dup_cached = cache.get(RobotId("robot-2"))
    assert dup_cached is not None
    assert dup_cached.state == r2_v3_t4
    assert dup_cached.state.state_version == 3
    assert dup_cached.state.updated_at_tick == 4
    assert dup_cached.observed_at_tick == 6

    # Equal version duplicate observed at an earlier tick keeps the newer observed_at_tick.
    assert cache.ingest(r2_v3_t4, observed_at_tick=5) is StateFreshnessStatus.DUPLICATE
    dup_cached_after = cache.get(RobotId("robot-2"))
    assert dup_cached_after is not None and dup_cached_after.observed_at_tick == 6

    # 5. Lower version is STALE and does not overwrite stored snapshot.
    assert cache.ingest(r2_v2_t2, observed_at_tick=7) is StateFreshnessStatus.STALE
    assert cache.get(RobotId("robot-2")) == dup_cached_after

    # 6. Equal version with changed position, health, battery, or updated_at_tick rejected.
    bad_pos = _make_perceived_robot(
        "robot-2",
        x=4,
        y=2,
        availability=RobotAvailability.NAVIGATING,
        state_version=3,
        updated_at_tick=4,
    )
    with pytest.raises(StateVersionError, match="Contradictory update"):
        cache.ingest(bad_pos, observed_at_tick=7)

    bad_health = _make_perceived_robot(
        "robot-2",
        x=3,
        y=2,
        availability=RobotAvailability.NAVIGATING,
        health=RobotHealthStatus.DEGRADED,
        state_version=3,
        updated_at_tick=4,
    )
    with pytest.raises(StateVersionError, match="Contradictory update"):
        cache.ingest(bad_health, observed_at_tick=7)

    bad_battery = _make_perceived_robot(
        "robot-2",
        x=3,
        y=2,
        availability=RobotAvailability.NAVIGATING,
        battery_level=40.0,
        state_version=3,
        updated_at_tick=4,
    )
    with pytest.raises(StateVersionError, match="Contradictory update"):
        cache.ingest(bad_battery, observed_at_tick=7)

    bad_source_tick = _make_perceived_robot(
        "robot-2",
        x=3,
        y=2,
        availability=RobotAvailability.NAVIGATING,
        state_version=3,
        updated_at_tick=5,
    )
    with pytest.raises(StateVersionError, match="conflicting updated_at_tick"):
        cache.ingest(bad_source_tick, observed_at_tick=7)

    # 7. Higher version with regressive source updated_at_tick rejected.
    regressive_source = _make_perceived_robot(
        "robot-2",
        x=3,
        y=2,
        state_version=4,
        updated_at_tick=3,
    )
    with pytest.raises(StateVersionError, match="Regressive updated_at_tick"):
        cache.ingest(regressive_source, observed_at_tick=7)

    # 8. Higher version with regressive observed_at_tick cannot roll back cache.
    regressive_obs = _make_perceived_robot(
        "robot-2",
        x=4,
        y=2,
        state_version=4,
        updated_at_tick=4,
    )
    with pytest.raises(StateVersionError, match="Regressive observed_at_tick"):
        cache.ingest(regressive_obs, observed_at_tick=5)

    # 9. Source updated_at_tick > observed_at_tick rejected.
    future_source = _make_perceived_robot("robot-2", x=4, y=2, state_version=4, updated_at_tick=10)
    with pytest.raises(StateVersionError, match="exceeds observed_at_tick"):
        cache.ingest(future_source, observed_at_tick=8)

    # Prior accepted snapshot preserved untouched after every failure.
    assert cache.get(RobotId("robot-2")) == dup_cached_after

    # 10. Self observation rejected cleanly.
    self_obs = _make_perceived_robot("robot-1", state_version=0, updated_at_tick=0)
    with pytest.raises(StateVersionError, match="cannot ingest self observation"):
        cache.ingest(self_obs, observed_at_tick=8)

    # 11. Additional peers remain sorted by RobotId regardless of ingestion order.
    r4 = _make_perceived_robot("robot-4", x=5, y=1, state_version=0, updated_at_tick=1)
    r3 = _make_perceived_robot("robot-3", x=1, y=4, state_version=0, updated_at_tick=1)
    assert cache.ingest(r4, observed_at_tick=7) is StateFreshnessStatus.ACCEPTED
    assert cache.ingest(r3, observed_at_tick=7) is StateFreshnessStatus.ACCEPTED
    assert [entry.state.robot_id for entry in cache.snapshots()] == [
        RobotId("robot-2"),
        RobotId("robot-3"),
        RobotId("robot-4"),
    ]

    # 12. Zero wall-clock or random dependencies inside state module.
    forbidden = {"time", "datetime", "random", "uuid"}
    tree = ast.parse(inspect.getsource(state_module))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name.split(".")[0] not in forbidden
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            assert node.module.split(".")[0] not in forbidden


def _make_open_map(width: int = 8, height: int = 4) -> WarehouseMap:
    cells = tuple(
        Cell(coord=GridCoord(x=x, y=y), kind=CellKind.TRAVERSABLE)
        for y in range(height)
        for x in range(width)
    )
    return WarehouseMap(map_id=MapId("state-snap-map"), width=width, height=height, cells=cells)


def test_robot_agent_local_state_versioning_and_isolation() -> None:
    initial = _make_robot_state("robot-1", x=1, y=1, state_version=1, updated_at_tick=2)
    agent_a = RobotAgent(initial)
    agent_b = RobotAgent(initial)

    assert agent_a.local_state == initial
    assert agent_a.local_state is not initial
    assert agent_a.local_state is not agent_b.local_state
    assert agent_a.local_state_snapshot.sim_tick == 2
    assert agent_a.local_state_snapshot.local_state == agent_a.local_state

    # Valid newer state accepted without mutating prior state object.
    previous = agent_a.local_state
    newer = previous.with_updates(position=GridCoord(x=2, y=1), state_version=2, updated_at_tick=4)
    assert agent_a.update_local_state(newer) is StateFreshnessStatus.ACCEPTED
    assert agent_a.local_state == newer
    assert agent_a.local_state is not newer
    assert previous.state_version == 1
    assert agent_a.local_state_snapshot.sim_tick == 4
    # Independent sibling agent remains at version 1.
    assert agent_b.local_state.state_version == 1

    # Duplicate equal-version/identical-content update classified DUPLICATE.
    assert agent_a.update_local_state(newer) is StateFreshnessStatus.DUPLICATE

    # Stale lower state_version classified STALE without replacing state.
    assert agent_a.update_local_state(initial) is StateFreshnessStatus.STALE
    assert agent_a.local_state.state_version == 2

    # Equal-version conflicting content rejected cleanly, leaving state intact.
    conflicting = newer.with_updates(position=GridCoord(x=3, y=1))
    with pytest.raises(StateVersionError, match="Contradictory update"):
        agent_a.update_local_state(conflicting)
    assert agent_a.local_state == newer

    # Foreign RobotId rejected cleanly.
    foreign = _make_robot_state("robot-foreign", state_version=3, updated_at_tick=5)
    with pytest.raises(StateVersionError, match="foreign robot_id"):
        agent_a.update_local_state(foreign)

    # Higher state_version with regressive updated_at_tick rejected cleanly.
    regressive = newer.with_updates(state_version=3, updated_at_tick=3)
    with pytest.raises(StateVersionError, match="Regressive updated_at_tick"):
        agent_a.update_local_state(regressive)

    # Unvalidated model_construct data caught on reconstruction and validation.
    corrupt = RobotState.model_construct(
        robot_id=RobotId("robot-1"),
        position=GridCoord(x=2, y=1),
        battery_level=500.0,
        battery_capacity=100.0,
        health=RobotHealthStatus.HEALTHY,
        availability=RobotAvailability.IDLE,
        current_task_id=None,
        current_path=Path(),
        state_version=3,
        updated_at_tick=5,
    )
    with pytest.raises(StateVersionError, match="Invalid RobotState"):
        agent_a.update_local_state(corrupt)
    assert agent_a.local_state == newer


def test_agent_perception_ingestion_retention_and_policy_snapshot() -> None:
    wmap = _make_open_map()
    r1_t1 = _make_robot_state("robot-1", x=1, y=1, state_version=0, updated_at_tick=1)
    r2_t1 = _make_robot_state("robot-2", x=2, y=1, state_version=1, updated_at_tick=1)
    r3_t1 = _make_robot_state("robot-3", x=1, y=2, state_version=0, updated_at_tick=1)

    snap_t1 = WorldSnapshot(
        sim_tick=1,
        state=RuntimeWorldSnapshot(
            sim_tick=1, warehouse_map=wmap, robots=(r1_t1, r2_t1, r3_t1)
        ).to_json_state(),
    )

    seen_snapshots: list[LocalStateSnapshot] = []

    class _SnapshotAwarePolicy:
        def select_decision(
            self,
            *,
            local_state: RobotState,
            perception: LocalPerception,
            local_intent: LocalIntent | None,
            local_state_snapshot: LocalStateSnapshot,
            sim_tick: int,
            inbox: tuple[DeliveredMessage, ...],
        ) -> AgentDecisionOutput:
            _ = (perception, local_intent, inbox)
            seen_snapshots.append(local_state_snapshot)
            return AgentDecisionOutput(
                proposed_action=ProposedAction(
                    robot_id=local_state.robot_id,
                    sim_tick=sim_tick,
                    direction=MovementDirection.WAIT,
                    target_cell=local_state.position,
                    metadata=FrozenJsonMap({"known_peers": len(local_state_snapshot.peer_states)}),
                )
            )

    agent_a = RobotAgent(
        r1_t1,
        policy=_SnapshotAwarePolicy(),
        perception_config=PerceptionConfig(radius=2),
    )
    agent_b = RobotAgent(r3_t1, perception_config=PerceptionConfig(radius=2))

    # Tick 1: agent_a observes r2 and r3; agent_b independently observes r1 and r2.
    out_a1 = agent_a.decide(snap_t1, ())
    _ = agent_b.decide(snap_t1, ())
    assert out_a1.proposed_action.metadata["known_peers"] == 2
    assert len(agent_a.peer_states) == 2
    assert agent_a.local_state_snapshot.sim_tick == 1
    assert agent_b.local_state_snapshot.peer_ids == (RobotId("robot-1"), RobotId("robot-2"))
    # Separate agent caches never share PeerStateSnapshot objects.
    peer2_a = agent_a.local_state_snapshot.find_peer(RobotId("robot-2"))
    peer2_b = agent_b.local_state_snapshot.find_peer(RobotId("robot-2"))
    assert peer2_a is not None and peer2_b is not None and peer2_a is not peer2_b

    # Tick 3: r2 moves out of radius (x=7, y=3) with state_version=2, while r3 stays nearby.
    # agent_a retains r2's last-known tick-1 v1 snapshot without silently deleting it!
    r2_far = _make_robot_state("robot-2", x=7, y=3, state_version=2, updated_at_tick=3)
    r3_t3 = _make_robot_state("robot-3", x=1, y=2, state_version=1, updated_at_tick=3)
    snap_t3 = WorldSnapshot(
        sim_tick=3,
        state=RuntimeWorldSnapshot(
            sim_tick=3, warehouse_map=wmap, robots=(r1_t1, r2_far, r3_t3)
        ).to_json_state(),
    )
    out_a3 = agent_a.decide(snap_t3, ())
    assert out_a3.proposed_action.metadata["known_peers"] == 2
    retained_r2 = agent_a.local_state_snapshot.find_peer(RobotId("robot-2"))
    updated_r3 = agent_a.local_state_snapshot.find_peer(RobotId("robot-3"))
    assert retained_r2 is not None
    assert retained_r2.state.state_version == 1
    assert retained_r2.state.updated_at_tick == 1
    assert retained_r2.observed_at_tick == 1
    assert updated_r3 is not None and updated_r3.state.state_version == 1
    assert updated_r3.observed_at_tick == 3

    # Stale lower-version observation directly via observe_perception preserves newer cache.
    # Construct perception at tick 3 containing old r3 v0 -> STALE (and r2 unchanged!).
    snap_stale_r3 = WorldSnapshot(
        sim_tick=3,
        state=RuntimeWorldSnapshot(
            sim_tick=3, warehouse_map=wmap, robots=(r1_t1, r2_far, r3_t1)
        ).to_json_state(),
    )
    stale_perception = agent_a.perceive(snap_stale_r3)
    statuses = agent_a.observe_perception(stale_perception)
    assert statuses[RobotId("robot-3")] is StateFreshnessStatus.STALE
    r3_after = agent_a.local_state_snapshot.find_peer(RobotId("robot-3"))
    assert r3_after is not None and r3_after.state.state_version == 1

    # Duplicate tick-3 perception is deterministic and classifies DUPLICATE.
    dup_perception = agent_a.perceive(snap_t3)
    dup_statuses = agent_a.observe_perception(dup_perception)
    assert dup_statuses[RobotId("robot-3")] is StateFreshnessStatus.DUPLICATE
    assert agent_a.decide(snap_t3, ()) == out_a3

    # Regressive tick WorldSnapshot rejected cleanly without rolling back snapshot/cache.
    with pytest.raises(AgentDecisionError, match="Regressive perception tick"):
        agent_a.decide(snap_t1, ())
    assert agent_a.local_state_snapshot.sim_tick == 3

    # Contradictory peer observation during observe_perception leaves cache untouched (atomic).
    contradictory_r3 = _make_robot_state("robot-3", x=2, y=2, state_version=1, updated_at_tick=3)
    snap_bad_r3 = WorldSnapshot(
        sim_tick=4,
        state=RuntimeWorldSnapshot(
            sim_tick=4, warehouse_map=wmap, robots=(r1_t1, r2_far, contradictory_r3)
        ).to_json_state(),
    )
    with pytest.raises(AgentDecisionError, match="Contradictory update"):
        agent_a.decide(snap_bad_r3, ())
    assert agent_a.local_state_snapshot.sim_tick == 3
    r3_intact = agent_a.local_state_snapshot.find_peer(RobotId("robot-3"))
    assert r3_intact is not None and r3_intact.state.position == GridCoord(x=1, y=2)

    # Wrong-owner perception rejected on observe_perception.
    with pytest.raises(StateVersionError, match="cannot ingest perception owned by"):
        agent_a.observe_perception(agent_b.perceive(snap_t3))

    # Last snapshot delivered to policy contains latest accepted local + peer records.
    assert seen_snapshots[-1] == agent_a.local_state_snapshot


def test_nested_model_construct_revalidation_and_cache_atomicity() -> None:
    valid_local = _make_robot_state("robot-1", x=1, y=1, state_version=1, updated_at_tick=2)
    valid_peer = _make_perceived_robot("robot-2", x=2, y=1, state_version=1, updated_at_tick=2)
    valid_peer_snap = PeerStateSnapshot(state=valid_peer, observed_at_tick=3)

    # 1. Corrupted PerceivedRobot.model_construct() rejected by PeerStateSnapshot.
    corrupt_perceived = PerceivedRobot.model_construct(
        robot_id=RobotId("robot-2"),
        position=GridCoord(x=2, y=1),
        availability=RobotAvailability.IDLE,
        health=RobotHealthStatus.HEALTHY,
        battery_level=250.0,
        battery_capacity=100.0,
        state_version=1,
        updated_at_tick=2,
    )
    with pytest.raises(ValidationError, match="battery_level must not exceed battery_capacity"):
        PeerStateSnapshot(state=corrupt_perceived, observed_at_tick=3)

    # 2. Corrupted PeerStateSnapshot.model_construct() rejected by LocalStateSnapshot.
    corrupt_peer_snap_nested = PeerStateSnapshot.model_construct(
        state=corrupt_perceived,
        observed_at_tick=3,
    )
    with pytest.raises(ValidationError, match="battery_level must not exceed battery_capacity"):
        LocalStateSnapshot(
            robot_id=RobotId("robot-1"),
            sim_tick=4,
            local_state=valid_local,
            peer_states=(corrupt_peer_snap_nested,),
        )

    # 3. Corrupted RobotState.model_construct() rejected by LocalStateSnapshot.
    corrupt_local_state = RobotState.model_construct(
        robot_id=RobotId("robot-1"),
        position=GridCoord(x=1, y=1),
        battery_level=180.0,
        battery_capacity=100.0,
        health=RobotHealthStatus.HEALTHY,
        availability=RobotAvailability.IDLE,
        current_task_id=None,
        current_path=Path(),
        state_version=1,
        updated_at_tick=2,
    )
    with pytest.raises(ValidationError, match="battery_level must not exceed battery_capacity"):
        LocalStateSnapshot(
            robot_id=RobotId("robot-1"),
            sim_tick=4,
            local_state=corrupt_local_state,
            peer_states=(valid_peer_snap,),
        )

    # 4. Corrupted nested peer whose source updated_at_tick exceeds observed_at_tick rejected.
    future_source_peer = _make_perceived_robot(
        "robot-2", x=2, y=1, state_version=1, updated_at_tick=5
    )
    corrupt_tick_peer_snap = PeerStateSnapshot.model_construct(
        state=future_source_peer,
        observed_at_tick=3,
    )
    with pytest.raises(ValidationError, match="cannot exceed observed_at_tick"):
        LocalStateSnapshot(
            robot_id=RobotId("robot-1"),
            sim_tick=6,
            local_state=valid_local,
            peer_states=(corrupt_tick_peer_snap,),
        )

    # 5. Corrupted nested peer whose observed_at_tick exceeds enclosing sim_tick rejected.
    future_obs_peer_snap = PeerStateSnapshot.model_construct(
        state=valid_peer,
        observed_at_tick=8,
    )
    with pytest.raises(ValidationError, match="cannot exceed enclosing snapshot sim_tick"):
        LocalStateSnapshot(
            robot_id=RobotId("robot-1"),
            sim_tick=4,
            local_state=valid_local,
            peer_states=(future_obs_peer_snap,),
        )

    # 6 & 7. Corrupted nested model via PeerStateCache.ingest_perception & build_local_snapshot
    #        rejected cleanly and leaves existing cache entries intact.
    cache = PeerStateCache(owner_id=RobotId("robot-1"))
    assert cache.ingest(valid_peer, observed_at_tick=2) is StateFreshnessStatus.ACCEPTED
    before_entries = cache.snapshots()

    corrupt_perception = LocalPerception.model_construct(
        observer_id=RobotId("robot-1"),
        observer_position=GridCoord(x=1, y=1),
        sim_tick=5,
        map_id=MapId("m"),
        map_width=4,
        map_height=4,
        perception_radius=2,
        perceived_cells=(
            PerceivedCell(
                coord=GridCoord(x=1, y=1),
                kind=CellKind.TRAVERSABLE,
                is_traversable=True,
                occupancy=CellOccupancyStatus.SELF,
                occupant_robot_id=RobotId("robot-1"),
            ),
        ),
        nearby_obstacles=(),
        nearby_robots=(
            _make_perceived_robot("robot-3", x=2, y=1, state_version=0, updated_at_tick=5),
        ),
    )
    with pytest.raises(StateVersionError, match="Invalid LocalPerception"):
        cache.ingest_perception(corrupt_perception, local_state=valid_local)
    assert cache.snapshots() == before_entries

    valid_perception = LocalPerception(
        observer_id=RobotId("robot-1"),
        observer_position=GridCoord(x=1, y=1),
        sim_tick=5,
        map_id=MapId("m"),
        map_width=4,
        map_height=4,
        perception_radius=2,
        perceived_cells=(
            PerceivedCell(
                coord=GridCoord(x=1, y=1),
                kind=CellKind.TRAVERSABLE,
                is_traversable=True,
                occupancy=CellOccupancyStatus.SELF,
                occupant_robot_id=RobotId("robot-1"),
            ),
            PerceivedCell(
                coord=GridCoord(x=2, y=1),
                kind=CellKind.TRAVERSABLE,
                is_traversable=True,
                occupancy=CellOccupancyStatus.OCCUPIED_BY_ROBOT,
                occupant_robot_id=RobotId("robot-3"),
            ),
        ),
        nearby_obstacles=(),
        nearby_robots=(
            _make_perceived_robot("robot-3", x=2, y=1, state_version=0, updated_at_tick=5),
        ),
    )
    with pytest.raises(StateVersionError, match="Failed to assemble LocalStateSnapshot"):
        cache.ingest_perception(valid_perception, local_state=corrupt_local_state)
    # Failed LocalStateSnapshot assembly must NOT leave robot-3 committed in cache!
    assert cache.snapshots() == before_entries

    with pytest.raises(StateVersionError, match="Failed to construct LocalStateSnapshot"):
        cache.build_local_snapshot(local_state=corrupt_local_state, sim_tick=5)
    assert cache.snapshots() == before_entries

    # 8. Valid snapshots still construct cleanly.
    built_valid = cache.build_local_snapshot(local_state=valid_local, sim_tick=5)
    assert built_valid.peer_ids == (RobotId("robot-2"),)


def test_iterable_peer_states_validation_and_generator_bypass_closure() -> None:
    valid_local = _make_robot_state("robot-1", x=1, y=1, state_version=1, updated_at_tick=4)
    peer_2 = PeerStateSnapshot(
        state=_make_perceived_robot("robot-2", x=2, y=1, state_version=1, updated_at_tick=2),
        observed_at_tick=3,
    )
    peer_3 = PeerStateSnapshot(
        state=_make_perceived_robot("robot-3", x=3, y=1, state_version=2, updated_at_tick=3),
        observed_at_tick=4,
    )

    # 1. Generator containing corrupted PeerStateSnapshot.model_construct() (source > observed)
    future_source_peer = _make_perceived_robot(
        "robot-4", x=4, y=1, state_version=1, updated_at_tick=6
    )
    corrupt_peer_snap = PeerStateSnapshot.model_construct(
        state=future_source_peer,
        observed_at_tick=3,
    )
    with pytest.raises(ValidationError, match="cannot exceed observed_at_tick"):
        LocalStateSnapshot(
            robot_id=RobotId("robot-1"),
            sim_tick=8,
            local_state=valid_local,
            peer_states=cast(Any, (item for item in (peer_2, corrupt_peer_snap))),
        )

    # 2. Generator containing PeerStateSnapshot.model_construct() wrapping corrupted PerceivedRobot
    corrupt_perceived = PerceivedRobot.model_construct(
        robot_id=RobotId("robot-5"),
        position=GridCoord(x=2, y=2),
        availability=RobotAvailability.IDLE,
        health=RobotHealthStatus.HEALTHY,
        battery_level=150.0,
        battery_capacity=100.0,
        state_version=1,
        updated_at_tick=2,
    )
    nested_corrupt_snap = PeerStateSnapshot.model_construct(
        state=corrupt_perceived,
        observed_at_tick=4,
    )
    with pytest.raises(ValidationError, match="battery_level must not exceed battery_capacity"):
        LocalStateSnapshot(
            robot_id=RobotId("robot-1"),
            sim_tick=5,
            local_state=valid_local,
            peer_states=cast(Any, iter([peer_2, nested_corrupt_snap])),
        )

    # 3, 4 & 5. Valid generator, iterator, list, and tuple produce canonical ascending ordering.
    from_generator = LocalStateSnapshot(
        robot_id=RobotId("robot-1"),
        sim_tick=5,
        local_state=valid_local,
        peer_states=cast(Any, (item for item in (peer_3, peer_2))),
    )
    from_iterator = LocalStateSnapshot(
        robot_id=RobotId("robot-1"),
        sim_tick=5,
        local_state=valid_local,
        peer_states=cast(Any, iter([peer_3, peer_2])),
    )
    from_list = LocalStateSnapshot(
        robot_id=RobotId("robot-1"),
        sim_tick=5,
        local_state=valid_local,
        peer_states=cast(Any, [peer_3, peer_2]),
    )
    from_tuple = LocalStateSnapshot(
        robot_id=RobotId("robot-1"),
        sim_tick=5,
        local_state=valid_local,
        peer_states=(peer_3, peer_2),
    )
    expected_ids = (RobotId("robot-2"), RobotId("robot-3"))
    assert from_generator.peer_ids == expected_ids
    assert from_iterator == from_generator
    assert from_list == from_generator
    assert from_tuple == from_generator

    # Non-sequence invalid iterable types (str, bytes, mapping) remain rejected cleanly.
    with pytest.raises(ValidationError):
        LocalStateSnapshot(
            robot_id=RobotId("robot-1"),
            sim_tick=5,
            local_state=valid_local,
            peer_states=cast(Any, "robot-2"),
        )
    with pytest.raises(ValidationError):
        LocalStateSnapshot(
            robot_id=RobotId("robot-1"),
            sim_tick=5,
            local_state=valid_local,
            peer_states=cast(Any, {"robot-2": peer_2}),
        )

    # 6. Cache remains unchanged when invalid iterable peer input fails validation.
    cache = PeerStateCache(owner_id=RobotId("robot-1"))
    assert cache.ingest(peer_2.state, observed_at_tick=3) is StateFreshnessStatus.ACCEPTED
    before_cache = cache.snapshots()
    with pytest.raises(ValidationError):
        LocalStateSnapshot(
            robot_id=RobotId("robot-1"),
            sim_tick=5,
            local_state=valid_local,
            peer_states=cast(Any, (item for item in (*before_cache, nested_corrupt_snap))),
        )
    assert cache.snapshots() == before_cache


def test_robot_agent_update_local_state_accepts_skipped_lifecycle_versions() -> None:
    class _WaitOnlyPolicy:
        def select_decision(
            self,
            *,
            local_state: RobotState,
            perception: LocalPerception,
            local_intent: LocalIntent | None,
            local_state_snapshot: LocalStateSnapshot,
            sim_tick: int,
            inbox: tuple[object, ...],
        ) -> AgentDecisionOutput:
            _ = (local_state, perception, local_intent, local_state_snapshot, inbox)
            return AgentDecisionOutput(
                proposed_action=ProposedAction(
                    robot_id=RobotId("robot-1"),
                    sim_tick=sim_tick,
                    direction=MovementDirection.WAIT,
                )
            )

    initial = _make_robot_state(
        "robot-1",
        x=1,
        y=1,
        state_version=0,
        updated_at_tick=0,
    )
    agent = RobotAgent(initial, policy=_WaitOnlyPolicy())

    # Agent receives authoritative version 2 directly (skipping intermediate ASSIGNED v1).
    navigating_v2 = initial.with_updates(
        availability=RobotAvailability.NAVIGATING,
        current_task_id=TaskId("task-01"),
        state_version=2,
        updated_at_tick=2,
    )
    assert agent.update_local_state(navigating_v2) is StateFreshnessStatus.ACCEPTED
    assert agent.local_state == navigating_v2

    # Late intermediate ASSIGNED v1 arrives afterwards -> cleanly classified STALE.
    stale_v1 = initial.with_updates(
        availability=RobotAvailability.ASSIGNED,
        current_task_id=TaskId("task-01"),
        state_version=1,
        updated_at_tick=1,
    )
    assert agent.update_local_state(stale_v1) is StateFreshnessStatus.STALE
    assert agent.local_state == navigating_v2

    # Authoritative release back to IDLE v5 accepted cleanly across skipped steps.
    idle_v5 = navigating_v2.with_updates(
        availability=RobotAvailability.IDLE,
        current_task_id=None,
        state_version=5,
        updated_at_tick=5,
    )
    assert agent.update_local_state(idle_v5) is StateFreshnessStatus.ACCEPTED
    assert agent.local_state == idle_v5

    # Same version with conflicting availability raises StateVersionError cleanly.
    conflicting_v5 = idle_v5.with_updates(availability=RobotAvailability.CHARGING)
    with pytest.raises(StateVersionError, match="Contradictory"):
        agent.update_local_state(conflicting_v5)
