"""Unit tests for PeerStateSnapshot, LocalStateSnapshot, and PeerStateCache (Roadmap 3.4)."""

from __future__ import annotations

import ast
import inspect
import json
from typing import Any, cast

import pytest
from pydantic import ValidationError

from edgefleet.agents import state as state_module
from edgefleet.agents.perception import PerceivedRobot
from edgefleet.agents.state import (
    LocalStateSnapshot,
    PeerStateCache,
    PeerStateSnapshot,
    StateFreshnessStatus,
    StateVersionError,
)
from edgefleet.domain.geometry import GridCoord
from edgefleet.domain.identifiers import RobotId
from edgefleet.domain.navigation import Path
from edgefleet.domain.robot import RobotAvailability, RobotHealthStatus, RobotState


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
