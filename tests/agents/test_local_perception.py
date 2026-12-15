"""Comprehensive unit tests for agent-local perception and occupancy views (Roadmap 3.2)."""

from __future__ import annotations

from pathlib import Path as FsPath
from typing import Any, cast

import pytest
from pydantic import ValidationError

from edgefleet.agents import (
    DEFAULT_PERCEPTION_RADIUS,
    AgentDecisionError,
    CellOccupancyStatus,
    LocalIntent,
    LocalPerception,
    LocalStateSnapshot,
    PerceivedCell,
    PerceivedRobot,
    PerceptionConfig,
    PerceptionError,
    RobotAgent,
    build_local_perception,
)
from edgefleet.domain.geometry import GridCoord, MovementDirection
from edgefleet.domain.identifiers import (
    FrozenJsonMap,
    MapId,
    ObstacleId,
    RobotId,
    StationId,
)
from edgefleet.domain.navigation import Path
from edgefleet.domain.robot import RobotAvailability, RobotHealthStatus, RobotState
from edgefleet.domain.warehouse import (
    Cell,
    CellKind,
    StaticObstacle,
    Station,
    StationType,
    WarehouseMap,
)
from edgefleet.maps import load_map_from_file
from edgefleet.simulation import (
    AgentDecisionOutput,
    DeliveredMessage,
    ProposedAction,
    RuntimeWorldSnapshot,
    WorldSnapshot,
)


def _make_warehouse_with_obstacles_and_stations() -> WarehouseMap:
    """Construct a 6x5 asymmetric map with top-left origin, stations, and static obstacles."""
    width, height = 6, 5
    obstacle_specs = {
        GridCoord(x=2, y=1): StaticObstacle(
            obstacle_id=ObstacleId("obs-shelf-a"),
            position=GridCoord(x=2, y=1),
            label="Aisle Shelf A",
        ),
        GridCoord(x=4, y=3): StaticObstacle(
            obstacle_id=ObstacleId("obs-pillar-b"),
            position=GridCoord(x=4, y=3),
            label="Support Pillar B",
        ),
    }
    cells = tuple(
        Cell(
            coord=GridCoord(x=x, y=y),
            kind=CellKind.OBSTACLE
            if GridCoord(x=x, y=y) in obstacle_specs
            else CellKind.TRAVERSABLE,
        )
        for y in range(height)
        for x in range(width)
    )
    pickups = (
        Station(
            station_id=StationId("pick-1"),
            position=GridCoord(x=1, y=1),
            station_type=StationType.PICKUP,
            label="Pickup North",
        ),
    )
    dropoffs = (
        Station(
            station_id=StationId("drop-1"),
            position=GridCoord(x=3, y=2),
            station_type=StationType.DROPOFF,
            label="Dropoff Center",
        ),
    )
    return WarehouseMap(
        map_id=MapId("perception-test-6x5"),
        width=width,
        height=height,
        cells=cells,
        static_obstacles=tuple(obstacle_specs.values()),
        pickup_stations=pickups,
        drop_off_stations=dropoffs,
    )


def _make_robot(
    robot_id: str,
    *,
    x: int,
    y: int,
    availability: RobotAvailability = RobotAvailability.IDLE,
    health: RobotHealthStatus = RobotHealthStatus.HEALTHY,
    battery_level: float = 90.0,
    battery_capacity: float = 100.0,
    state_version: int = 0,
    updated_at_tick: int = 0,
) -> RobotState:
    return RobotState(
        robot_id=RobotId(robot_id),
        position=GridCoord(x=x, y=y),
        battery_level=battery_level,
        battery_capacity=battery_capacity,
        health=health,
        availability=availability,
        current_task_id=None,
        current_path=Path(),
        state_version=state_version,
        updated_at_tick=updated_at_tick,
    )


def _snapshot_from_runtime(runtime: RuntimeWorldSnapshot) -> WorldSnapshot:
    return WorldSnapshot(sim_tick=runtime.sim_tick, state=runtime.to_json_state())


def test_map_perception_dimensions_radius_stations_obstacles_and_clipping() -> None:
    assert DEFAULT_PERCEPTION_RADIUS == 2
    assert PerceptionConfig().radius == 2

    warehouse_map = _make_warehouse_with_obstacles_and_stations()
    r1 = _make_robot("robot-01", x=2, y=2, updated_at_tick=4)
    runtime = RuntimeWorldSnapshot(sim_tick=4, warehouse_map=warehouse_map, robots=(r1,))
    snapshot = _snapshot_from_runtime(runtime)

    perception = build_local_perception(
        observer_id=r1.robot_id,
        observer_position=r1.position,
        snapshot=snapshot,
    )

    assert perception.map_id == MapId("perception-test-6x5")
    assert perception.map_width == 6
    assert perception.map_height == 5
    assert perception.sim_tick == 4
    assert perception.perception_radius == 2

    # Manhattan radius 2 centered at (2, 2) on a 6x5 map covers 13 full diamond cells.
    assert len(perception.perceived_cells) == 13
    expected_coords = [
        (0, 2),
        (1, 1),
        (1, 2),
        (1, 3),
        (2, 0),
        (2, 1),
        (2, 2),
        (2, 3),
        (2, 4),
        (3, 1),
        (3, 2),
        (3, 3),
        (4, 2),
    ]
    assert [(c.coord.y, c.coord.x) for c in perception.perceived_cells] == expected_coords

    # Radius-boundary cells (distance == 2) included; distance == 3 excluded & not traversable!
    assert perception.is_observed(GridCoord(x=4, y=2)) is True
    assert perception.is_observed(GridCoord(x=0, y=2)) is True
    assert perception.is_observed(GridCoord(x=2, y=0)) is True
    assert perception.is_observed(GridCoord(x=2, y=4)) is True
    assert perception.is_observed(GridCoord(x=5, y=2)) is False
    assert perception.cell_at(GridCoord(x=5, y=2)) is None
    assert perception.occupancy_at(GridCoord(x=5, y=2)) is None
    # Unobserved traversable cell must NOT report as known traversable.
    assert perception.is_known_traversable(GridCoord(x=5, y=2)) is False

    # Static obstacle at (2, 1) is in range (dist=1); (4, 3) is out of range (dist=3).
    obs_cell = perception.cell_at(GridCoord(x=2, y=1))
    assert obs_cell is not None
    assert obs_cell.kind is CellKind.OBSTACLE
    assert obs_cell.is_traversable is False
    assert obs_cell.static_obstacle is not None
    assert obs_cell.static_obstacle.obstacle_id == ObstacleId("obs-shelf-a")
    assert perception.is_known_traversable(GridCoord(x=2, y=1)) is False
    assert [obs.obstacle_id for obs in perception.nearby_obstacles] == [ObstacleId("obs-shelf-a")]

    # Stations inside range preserve type and identity.
    pick_cell = perception.cell_at(GridCoord(x=1, y=1))
    drop_cell = perception.cell_at(GridCoord(x=3, y=2))
    assert pick_cell is not None and pick_cell.station is not None
    assert pick_cell.station.station_id == StationId("pick-1")
    assert pick_cell.station.station_type is StationType.PICKUP
    assert drop_cell is not None and drop_cell.station is not None
    assert drop_cell.station.station_id == StationId("drop-1")
    assert drop_cell.station.station_type is StationType.DROPOFF

    # Corner clipping at top-left (0, 0) with radius 2.
    corner_robot = _make_robot("robot-corner", x=0, y=0, updated_at_tick=4)
    corner_runtime = RuntimeWorldSnapshot(
        sim_tick=4,
        warehouse_map=warehouse_map,
        robots=(corner_robot,),
    )
    corner_perception = build_local_perception(
        observer_id=corner_robot.robot_id,
        observer_position=corner_robot.position,
        snapshot=_snapshot_from_runtime(corner_runtime),
        config=PerceptionConfig(radius=2),
    )
    assert [(c.coord.y, c.coord.x) for c in corner_perception.perceived_cells] == [
        (0, 0),
        (0, 1),
        (0, 2),
        (1, 0),
        (1, 1),
        (2, 0),
    ]

    # Radius 0 observes only the robot's own cell.
    zero_perception = build_local_perception(
        observer_id=r1.robot_id,
        observer_position=r1.position,
        snapshot=snapshot,
        config=PerceptionConfig(radius=0),
    )
    assert len(zero_perception.perceived_cells) == 1
    assert zero_perception.perceived_cells[0].coord == GridCoord(x=2, y=2)
    assert zero_perception.perceived_cells[0].occupancy is CellOccupancyStatus.SELF
    assert zero_perception.nearby_obstacles == ()
    assert zero_perception.nearby_robots == ()


def test_nearby_robot_perception_includes_failed_offline_and_excludes_self() -> None:
    warehouse_map = _make_warehouse_with_obstacles_and_stations()
    observer = _make_robot("robot-02", x=2, y=2, state_version=1, updated_at_tick=6)
    peer_c = _make_robot(
        "robot-03",
        x=3,
        y=2,
        availability=RobotAvailability.FAILED,
        health=RobotHealthStatus.FAILED,
        battery_level=12.5,
        state_version=4,
        updated_at_tick=6,
    )
    peer_a = _make_robot(
        "robot-01",
        x=1,
        y=1,
        availability=RobotAvailability.OFFLINE,
        health=RobotHealthStatus.LOW_BATTERY,
        battery_level=5.0,
        state_version=2,
        updated_at_tick=5,
    )
    far_peer = _make_robot("robot-09", x=5, y=4, updated_at_tick=6)

    runtime = RuntimeWorldSnapshot(
        sim_tick=6,
        warehouse_map=warehouse_map,
        robots=(peer_c, far_peer, observer, peer_a),
    )
    perception = build_local_perception(
        observer_id=observer.robot_id,
        observer_position=observer.position,
        snapshot=_snapshot_from_runtime(runtime),
        config=PerceptionConfig(radius=2),
    )

    assert [r.robot_id for r in perception.nearby_robots] == [
        RobotId("robot-01"),
        RobotId("robot-03"),
    ]
    assert observer.robot_id not in [r.robot_id for r in perception.nearby_robots]

    observed_r1, observed_r3 = perception.nearby_robots
    assert observed_r1.availability is RobotAvailability.OFFLINE
    assert observed_r1.health is RobotHealthStatus.LOW_BATTERY
    assert observed_r1.battery_level == 5.0
    assert observed_r1.state_version == 2
    assert observed_r1.updated_at_tick == 5
    assert observed_r3.availability is RobotAvailability.FAILED
    assert observed_r3.health is RobotHealthStatus.FAILED
    assert observed_r3.battery_level == 12.5


def test_occupancy_classification_and_contradiction_rejection() -> None:
    warehouse_map = _make_warehouse_with_obstacles_and_stations()
    observer = _make_robot("robot-1", x=1, y=2)
    peer = _make_robot("robot-2", x=1, y=1, availability=RobotAvailability.CHARGING)
    runtime = RuntimeWorldSnapshot(sim_tick=0, warehouse_map=warehouse_map, robots=(observer, peer))

    perception = build_local_perception(
        observer_id=observer.robot_id,
        observer_position=observer.position,
        snapshot=_snapshot_from_runtime(runtime),
        config=PerceptionConfig(radius=1),
    )

    assert perception.occupancy_at(GridCoord(x=1, y=2)) is CellOccupancyStatus.SELF
    assert perception.occupancy_at(GridCoord(x=1, y=1)) is CellOccupancyStatus.OCCUPIED_BY_ROBOT
    assert perception.occupancy_at(GridCoord(x=0, y=2)) is CellOccupancyStatus.FREE
    assert GridCoord(x=1, y=2) in perception.occupied_cells()
    assert GridCoord(x=1, y=1) in perception.occupied_cells()
    assert GridCoord(x=0, y=2) in perception.free_cells()

    self_cell = perception.cell_at(GridCoord(x=1, y=2))
    peer_cell = perception.cell_at(GridCoord(x=1, y=1))
    assert self_cell is not None and self_cell.occupant_robot_id == RobotId("robot-1")
    assert peer_cell is not None and peer_cell.occupant_robot_id == RobotId("robot-2")

    # Contradictory multi-robot occupancy on same cell rejected without silent winner.
    base_state = runtime.to_json_state().to_dict()
    dup_pos_robots = [
        _make_robot("robot-1", x=1, y=2).model_dump(mode="json"),
        _make_robot("robot-2", x=0, y=2).model_dump(mode="json"),
        _make_robot("robot-3", x=0, y=2).model_dump(mode="json"),
    ]
    contradictory_state = dict(base_state, robots=dup_pos_robots)
    with pytest.raises(PerceptionError, match="Contradictory occupancy"):
        build_local_perception(
            observer_id=RobotId("robot-1"),
            observer_position=GridCoord(x=1, y=2),
            snapshot=WorldSnapshot(sim_tick=0, state=FrozenJsonMap(contradictory_state)),
        )

    # Robot positioned on a static obstacle rejected as contradictory occupancy.
    obstacle_robot_state = dict(
        base_state,
        robots=[
            _make_robot("robot-1", x=1, y=2).model_dump(mode="json"),
            _make_robot("robot-2", x=2, y=1).model_dump(mode="json"),
        ],
    )
    with pytest.raises(PerceptionError, match="static obstacle cell"):
        build_local_perception(
            observer_id=RobotId("robot-1"),
            observer_position=GridCoord(x=1, y=2),
            snapshot=WorldSnapshot(sim_tick=0, state=FrozenJsonMap(obstacle_robot_state)),
        )

    # Observer missing from snapshot rejected cleanly.
    with pytest.raises(PerceptionError, match="missing from authoritative"):
        build_local_perception(
            observer_id=RobotId("robot-3"),
            observer_position=GridCoord(x=1, y=1),
            snapshot=_snapshot_from_runtime(runtime),
        )


def test_snapshot_validation_errors_and_immutability() -> None:
    warehouse_map = load_map_from_file(FsPath("examples/maps/warehouse_5x4.json"))
    robot = _make_robot("robot-1", x=0, y=0)
    runtime = RuntimeWorldSnapshot(sim_tick=2, warehouse_map=warehouse_map, robots=(robot,))
    valid_dict = runtime.to_json_state().to_dict()
    snapshot = WorldSnapshot(sim_tick=2, state=FrozenJsonMap(valid_dict))
    before_dump = snapshot.model_dump()

    # Valid run leaves original snapshot untouched.
    _ = build_local_perception(
        observer_id=robot.robot_id,
        observer_position=robot.position,
        snapshot=snapshot,
    )
    assert snapshot.model_dump() == before_dump

    # 1. Missing warehouse_map
    missing_map = dict(valid_dict)
    missing_map.pop("warehouse_map")
    with pytest.raises(PerceptionError, match="warehouse_map"):
        build_local_perception(
            observer_id=robot.robot_id,
            observer_position=robot.position,
            snapshot=WorldSnapshot(sim_tick=2, state=FrozenJsonMap(missing_map)),
        )

    # 2. Missing robots
    missing_robots = dict(valid_dict)
    missing_robots.pop("robots")
    with pytest.raises(PerceptionError, match="robots"):
        build_local_perception(
            observer_id=robot.robot_id,
            observer_position=robot.position,
            snapshot=WorldSnapshot(sim_tick=2, state=FrozenJsonMap(missing_robots)),
        )

    # 3. Invalid map dimensions
    bad_dims_map = dict(cast(dict[str, Any], valid_dict["warehouse_map"]), width=0)
    bad_dims_state = dict(valid_dict, width=0, warehouse_map=bad_dims_map)
    with pytest.raises(PerceptionError, match="warehouse_map"):
        build_local_perception(
            observer_id=robot.robot_id,
            observer_position=robot.position,
            snapshot=WorldSnapshot(sim_tick=2, state=FrozenJsonMap(bad_dims_state)),
        )

    # 4. Duplicate robot IDs
    dup_id_state = dict(
        valid_dict,
        robots=[
            _make_robot("robot-1", x=0, y=0).model_dump(mode="json"),
            _make_robot("robot-1", x=1, y=0).model_dump(mode="json"),
        ],
    )
    with pytest.raises(PerceptionError, match="Duplicate RobotId"):
        build_local_perception(
            observer_id=robot.robot_id,
            observer_position=robot.position,
            snapshot=WorldSnapshot(sim_tick=2, state=FrozenJsonMap(dup_id_state)),
        )

    # 5. Out-of-bounds robot position
    oob_robot_state = dict(
        valid_dict,
        robots=[_make_robot("robot-1", x=99, y=0).model_dump(mode="json")],
    )
    with pytest.raises(PerceptionError, match="out of bounds"):
        build_local_perception(
            observer_id=robot.robot_id,
            observer_position=robot.position,
            snapshot=WorldSnapshot(sim_tick=2, state=FrozenJsonMap(oob_robot_state)),
        )

    # 6. Wrong snapshot tick & negative PerceptionConfig radius
    wrong_tick_state = dict(valid_dict, sim_tick=3)
    with pytest.raises(PerceptionError, match="tick mismatch"):
        build_local_perception(
            observer_id=robot.robot_id,
            observer_position=robot.position,
            snapshot=WorldSnapshot(sim_tick=2, state=FrozenJsonMap(wrong_tick_state)),
        )
    with pytest.raises(ValidationError):
        PerceptionConfig(radius=-1)

    # 7. Malformed static obstacle data
    bad_obs_map = dict(
        cast(dict[str, Any], valid_dict["warehouse_map"]),
        static_obstacles=[{"obstacle_id": "bad", "position": {"x": 0, "y": 0}}],
    )
    bad_obs_state = dict(valid_dict, warehouse_map=bad_obs_map)
    with pytest.raises(PerceptionError, match="warehouse_map"):
        build_local_perception(
            observer_id=robot.robot_id,
            observer_position=robot.position,
            snapshot=WorldSnapshot(sim_tick=2, state=FrozenJsonMap(bad_obs_state)),
        )

    # 8. Out-of-bounds observer position rejected
    with pytest.raises(PerceptionError, match="out of bounds"):
        build_local_perception(
            observer_id=robot.robot_id,
            observer_position=GridCoord(x=9, y=9),
            snapshot=snapshot,
        )


def test_agent_policy_integration_determinism_and_reordered_input_invariance() -> None:
    warehouse_map = _make_warehouse_with_obstacles_and_stations()
    r1 = _make_robot("robot-1", x=1, y=1, updated_at_tick=1)
    r2 = _make_robot("robot-2", x=3, y=2, availability=RobotAvailability.NAVIGATING)
    runtime = RuntimeWorldSnapshot(sim_tick=1, warehouse_map=warehouse_map, robots=(r1, r2))
    snap = _snapshot_from_runtime(runtime)

    seen_perceptions: list[LocalPerception] = []

    class _PerceptionAwarePolicy:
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
            _ = (local_intent, local_state_snapshot, inbox)
            seen_perceptions.append(perception)
            # Custom policy can query perceived map and nearby robots without seeing WorldSnapshot.
            meta = FrozenJsonMap(
                {
                    "nearby_robot_count": len(perception.nearby_robots),
                    "obstacle_ahead": not perception.is_known_traversable(GridCoord(x=2, y=1)),
                }
            )
            return AgentDecisionOutput(
                proposed_action=ProposedAction(
                    robot_id=local_state.robot_id,
                    sim_tick=sim_tick,
                    direction=MovementDirection.WAIT,
                    target_cell=local_state.position,
                    metadata=meta,
                )
            )

    agent1 = RobotAgent(
        r1, policy=_PerceptionAwarePolicy(), perception_config=PerceptionConfig(radius=3)
    )
    agent2 = RobotAgent(r2, perception_config=PerceptionConfig(radius=1))

    d1_a = agent1.decide(snap, ())
    d1_b = agent1.decide(snap, ())
    d2 = agent2.decide(snap, ())

    assert d1_a == d1_b
    assert d1_a.proposed_action.metadata["nearby_robot_count"] == 1
    assert d1_a.proposed_action.metadata["obstacle_ahead"] is True
    assert d2.proposed_action.direction is MovementDirection.WAIT
    assert d2.proposed_action.target_cell == GridCoord(x=3, y=2)

    p_r1 = agent1.perceive(snap)
    p_r2 = agent2.perceive(snap)
    assert p_r1 is not p_r2
    assert p_r1.observer_id == RobotId("robot-1")
    assert p_r2.observer_id == RobotId("robot-2")
    assert len(seen_perceptions) == 2

    # Reordered raw source lists produce field-identical canonical LocalPerception.
    reordered_raw = runtime.to_json_state().to_dict()
    reordered_map = cast(dict[str, Any], reordered_raw["warehouse_map"])
    reordered_map["cells"] = list(reversed(reordered_map["cells"]))
    reordered_map["static_obstacles"] = list(reversed(reordered_map["static_obstacles"]))
    reordered_raw["robots"] = list(reversed(cast(list[Any], reordered_raw["robots"])))

    reordered_snap = WorldSnapshot(sim_tick=1, state=FrozenJsonMap(reordered_raw))
    p_r1_reordered = agent1.perceive(reordered_snap)
    assert p_r1_reordered == p_r1

    # Corrupt WorldSnapshot triggers AgentDecisionError cleanly on decide().
    with pytest.raises(AgentDecisionError, match="Local perception failed"):
        agent1.decide(WorldSnapshot(sim_tick=1, state={}), ())


def test_observer_presence_and_position_enforcement() -> None:
    warehouse_map = _make_warehouse_with_obstacles_and_stations()
    observer = _make_robot("robot-1", x=1, y=2, updated_at_tick=3)
    peer = _make_robot("robot-2", x=2, y=2, updated_at_tick=3)
    runtime = RuntimeWorldSnapshot(sim_tick=3, warehouse_map=warehouse_map, robots=(observer, peer))
    base_state = runtime.to_json_state().to_dict()

    # 1. Observer exists and position matches: accepted.
    accepted = build_local_perception(
        observer_id=observer.robot_id,
        observer_position=observer.position,
        snapshot=_snapshot_from_runtime(runtime),
    )
    assert accepted.observer_id == observer.robot_id
    assert accepted.occupancy_at(observer.position) is CellOccupancyStatus.SELF

    # 2. Observer absent while other robots exist: rejected.
    only_peer_state = dict(base_state, robots=[peer.model_dump(mode="json")])
    with pytest.raises(PerceptionError, match="missing from authoritative"):
        build_local_perception(
            observer_id=observer.robot_id,
            observer_position=observer.position,
            snapshot=WorldSnapshot(sim_tick=3, state=FrozenJsonMap(only_peer_state)),
        )

    # 3. Empty robot collection: rejected.
    empty_robots_state = dict(base_state, robots=[])
    with pytest.raises(PerceptionError, match="missing from authoritative"):
        build_local_perception(
            observer_id=observer.robot_id,
            observer_position=observer.position,
            snapshot=WorldSnapshot(sim_tick=3, state=FrozenJsonMap(empty_robots_state)),
        )

    # 4. Observer exists but serialized position differs: rejected.
    with pytest.raises(PerceptionError, match="contradicts WorldSnapshot position"):
        build_local_perception(
            observer_id=observer.robot_id,
            observer_position=GridCoord(x=0, y=2),
            snapshot=_snapshot_from_runtime(runtime),
        )

    # 5. Another robot occupies the observer's local position: rejected.
    collision_state = dict(
        base_state,
        robots=[
            _make_robot("robot-1", x=1, y=2, updated_at_tick=3).model_dump(mode="json"),
            _make_robot("robot-2", x=1, y=2, updated_at_tick=3).model_dump(mode="json"),
        ],
    )
    with pytest.raises(PerceptionError, match="Contradictory occupancy"):
        build_local_perception(
            observer_id=observer.robot_id,
            observer_position=GridCoord(x=1, y=2),
            snapshot=WorldSnapshot(sim_tick=3, state=FrozenJsonMap(collision_state)),
        )

    # 6. Duplicate observer IDs: rejected.
    duplicate_observer_state = dict(
        base_state,
        robots=[
            _make_robot("robot-1", x=1, y=2, updated_at_tick=3).model_dump(mode="json"),
            _make_robot("robot-1", x=2, y=2, updated_at_tick=3).model_dump(mode="json"),
        ],
    )
    with pytest.raises(PerceptionError, match="Duplicate RobotId"):
        build_local_perception(
            observer_id=observer.robot_id,
            observer_position=GridCoord(x=1, y=2),
            snapshot=WorldSnapshot(sim_tick=3, state=FrozenJsonMap(duplicate_observer_state)),
        )


def test_local_perception_model_occupancy_invariants() -> None:
    map_id = MapId("model-invariants-map")
    obs_pos = GridCoord(x=1, y=1)
    peer_pos = GridCoord(x=2, y=1)
    obstacle_pos = GridCoord(x=1, y=0)
    free_pos = GridCoord(x=0, y=1)

    obstacle_meta = StaticObstacle(
        obstacle_id=ObstacleId("obs-wall"),
        position=obstacle_pos,
    )
    peer_robot = PerceivedRobot(
        robot_id=RobotId("robot-2"),
        position=peer_pos,
        availability=RobotAvailability.IDLE,
        health=RobotHealthStatus.HEALTHY,
        battery_level=90.0,
        battery_capacity=100.0,
        state_version=0,
        updated_at_tick=1,
    )

    def _base_cells() -> dict[GridCoord, PerceivedCell]:
        return {
            obs_pos: PerceivedCell(
                coord=obs_pos,
                kind=CellKind.TRAVERSABLE,
                is_traversable=True,
                occupancy=CellOccupancyStatus.SELF,
                occupant_robot_id=RobotId("robot-1"),
            ),
            peer_pos: PerceivedCell(
                coord=peer_pos,
                kind=CellKind.TRAVERSABLE,
                is_traversable=True,
                occupancy=CellOccupancyStatus.OCCUPIED_BY_ROBOT,
                occupant_robot_id=RobotId("robot-2"),
            ),
            obstacle_pos: PerceivedCell(
                coord=obstacle_pos,
                kind=CellKind.OBSTACLE,
                is_traversable=False,
                static_obstacle=obstacle_meta,
                occupancy=CellOccupancyStatus.STATIC_OBSTACLE,
            ),
            free_pos: PerceivedCell(
                coord=free_pos,
                kind=CellKind.TRAVERSABLE,
                is_traversable=True,
                occupancy=CellOccupancyStatus.FREE,
            ),
        }

    def _build(
        cells: tuple[PerceivedCell, ...],
        *,
        nearby_obstacles: tuple[StaticObstacle, ...] = (obstacle_meta,),
        nearby_robots: tuple[PerceivedRobot, ...] = (peer_robot,),
    ) -> LocalPerception:
        return LocalPerception(
            observer_id=RobotId("robot-1"),
            observer_position=obs_pos,
            sim_tick=1,
            map_id=map_id,
            map_width=4,
            map_height=4,
            perception_radius=2,
            perceived_cells=cells,
            nearby_obstacles=nearby_obstacles,
            nearby_robots=nearby_robots,
        )

    # Sanity check: valid direct construction passes.
    valid = _build(tuple(_base_cells().values()))
    assert valid.observer_id == RobotId("robot-1")

    # 1. Second SELF cell rejected.
    c1 = _base_cells()
    c1[free_pos] = PerceivedCell(
        coord=free_pos,
        kind=CellKind.TRAVERSABLE,
        is_traversable=True,
        occupancy=CellOccupancyStatus.SELF,
        occupant_robot_id=RobotId("robot-1"),
    )
    with pytest.raises(ValidationError, match="exactly one SELF cell"):
        _build(tuple(c1.values()))

    # 2. SELF cell at a coordinate other than observer_position rejected.
    c2 = _base_cells()
    c2[obs_pos] = PerceivedCell(
        coord=obs_pos,
        kind=CellKind.TRAVERSABLE,
        is_traversable=True,
        occupancy=CellOccupancyStatus.FREE,
    )
    c2[free_pos] = PerceivedCell(
        coord=free_pos,
        kind=CellKind.TRAVERSABLE,
        is_traversable=True,
        occupancy=CellOccupancyStatus.SELF,
        occupant_robot_id=RobotId("robot-1"),
    )
    with pytest.raises(ValidationError, match="Observer SELF cell"):
        _build(tuple(c2.values()))

    # 3. SELF occupant ID different from observer_id rejected.
    c3 = _base_cells()
    c3[obs_pos] = PerceivedCell(
        coord=obs_pos,
        kind=CellKind.TRAVERSABLE,
        is_traversable=True,
        occupancy=CellOccupancyStatus.SELF,
        occupant_robot_id=RobotId("robot-99"),
    )
    with pytest.raises(ValidationError, match="Observer SELF cell"):
        _build(tuple(c3.values()))

    # 4. OCCUPIED_BY_ROBOT cell with no matching PerceivedRobot rejected.
    with pytest.raises(ValidationError, match="OCCUPIED_BY_ROBOT"):
        _build(tuple(_base_cells().values()), nearby_robots=())

    # 5. PerceivedRobot whose cell has a different occupant ID rejected.
    wrong_id_peer = PerceivedRobot(
        robot_id=RobotId("robot-other"),
        position=peer_pos,
        availability=RobotAvailability.IDLE,
        health=RobotHealthStatus.HEALTHY,
        battery_level=90.0,
        battery_capacity=100.0,
        state_version=0,
        updated_at_tick=1,
    )
    with pytest.raises(ValidationError, match="contradicting nearby_robots entry"):
        _build(tuple(_base_cells().values()), nearby_robots=(wrong_id_peer,))

    # 6. Nearby robot with no matching occupied cell rejected.
    c6 = _base_cells()
    c6[peer_pos] = PerceivedCell(
        coord=peer_pos,
        kind=CellKind.TRAVERSABLE,
        is_traversable=True,
        occupancy=CellOccupancyStatus.FREE,
    )
    with pytest.raises(ValidationError, match="OCCUPIED_BY_ROBOT"):
        _build(tuple(c6.values()), nearby_robots=(peer_robot,))

    # 7. Duplicate nearby robot positions rejected.
    dup_pos_peer = PerceivedRobot(
        robot_id=RobotId("robot-3"),
        position=peer_pos,
        availability=RobotAvailability.IDLE,
        health=RobotHealthStatus.HEALTHY,
        battery_level=90.0,
        battery_capacity=100.0,
        state_version=0,
        updated_at_tick=1,
    )
    with pytest.raises(ValidationError, match="Duplicate nearby robot position"):
        _build(tuple(_base_cells().values()), nearby_robots=(peer_robot, dup_pos_peer))

    # 8. Nearby obstacle whose identity differs from obstacle cell metadata rejected.
    mismatched_obs = StaticObstacle(
        obstacle_id=ObstacleId("obs-different"),
        position=obstacle_pos,
    )
    with pytest.raises(ValidationError, match="contradicts perceived obstacle cell"):
        _build(tuple(_base_cells().values()), nearby_obstacles=(mismatched_obs,))
