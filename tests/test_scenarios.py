"""Unit tests for reproducible warehouse scenario generation (Roadmap 2.4)."""

from __future__ import annotations

import random
from pathlib import Path

import pytest
from pydantic import ValidationError

from edgefleet.domain.geometry import GridCoord
from edgefleet.domain.identifiers import MapId, ObstacleId, RobotId, ScenarioId, StationId, TaskId
from edgefleet.domain.robot import RobotDefinition
from edgefleet.domain.task import TaskDefinition
from edgefleet.domain.warehouse import (
    Cell,
    CellKind,
    StaticObstacle,
    Station,
    StationType,
    WarehouseMap,
)
from edgefleet.maps import load_map_from_file
from edgefleet.scenarios import (
    SCENARIO_GENERATOR_VERSION,
    ScenarioCapacityError,
    ScenarioConfig,
    ScenarioGenerationError,
    WarehouseScenario,
    generate_scenario,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
EXAMPLE_MAP_PATH = REPO_ROOT / "examples" / "maps" / "warehouse_5x4.json"


def _make_custom_map(
    *,
    width: int = 6,
    height: int = 4,
    obstacles: tuple[GridCoord, ...] = (GridCoord(x=2, y=1), GridCoord(x=3, y=2)),
    include_pickup: bool = True,
    include_dropoff: bool = True,
) -> WarehouseMap:
    obs_set = set(obstacles)
    cells = tuple(
        Cell(
            coord=GridCoord(x=x, y=y),
            kind=CellKind.OBSTACLE if GridCoord(x=x, y=y) in obs_set else CellKind.TRAVERSABLE,
        )
        for y in range(height)
        for x in range(width)
    )
    static_obstacles = tuple(
        StaticObstacle(obstacle_id=ObstacleId(f"obs-{i}"), position=pos)
        for i, pos in enumerate(sorted(obs_set), start=1)
    )
    pickups = (
        (
            Station(
                station_id=StationId("p-1"),
                position=GridCoord(x=0, y=0),
                station_type=StationType.PICKUP,
            ),
            Station(
                station_id=StationId("p-2"),
                position=GridCoord(x=0, y=height - 1),
                station_type=StationType.PICKUP,
            ),
        )
        if include_pickup
        else ()
    )
    dropoffs = (
        (
            Station(
                station_id=StationId("d-1"),
                position=GridCoord(x=width - 1, y=0),
                station_type=StationType.DROPOFF,
            ),
            Station(
                station_id=StationId("d-2"),
                position=GridCoord(x=width - 1, y=height - 1),
                station_type=StationType.DROPOFF,
            ),
        )
        if include_dropoff
        else ()
    )
    return WarehouseMap(
        map_id=MapId(f"custom-{width}x{height}"),
        width=width,
        height=height,
        cells=cells,
        static_obstacles=static_obstacles,
        pickup_stations=pickups,
        drop_off_stations=dropoffs,
    )


def test_repeatability_and_serialization_with_loaded_5x4_map() -> None:
    warehouse = load_map_from_file(EXAMPLE_MAP_PATH)
    config = ScenarioConfig(
        scenario_id=ScenarioId("scen-demo-0"),
        seed=0,
        robot_count=4,
        task_count=6,
    )

    warehouse_snapshot = warehouse.model_dump_json()
    config_snapshot = config.model_dump_json()

    first = generate_scenario(warehouse, config)
    second = generate_scenario(warehouse, config)

    assert isinstance(first, WarehouseScenario)
    assert first == second
    assert first.model_dump_json() == second.model_dump_json()
    assert first.generator_version == SCENARIO_GENERATOR_VERSION
    assert first.seed == 0
    assert [r.robot_id for r in first.robots] == [
        RobotId("robot-01"),
        RobotId("robot-02"),
        RobotId("robot-03"),
        RobotId("robot-04"),
    ]
    assert [r.initial_position for r in first.robots] == [r.initial_position for r in second.robots]
    assert first.tasks == second.tasks
    assert WarehouseScenario.model_validate_json(first.model_dump_json()) == first

    # Input objects were not mutated.
    assert warehouse.model_dump_json() == warehouse_snapshot
    assert config.model_dump_json() == config_snapshot


def test_seed_isolation_and_global_random_unchanged() -> None:
    warehouse = _make_custom_map(width=6, height=4)
    random.seed(12345)
    global_before = random.getstate()

    s1 = generate_scenario(
        warehouse,
        ScenarioConfig(scenario_id=ScenarioId("s1"), seed=1, robot_count=4, task_count=8),
    )
    s2 = generate_scenario(
        warehouse,
        ScenarioConfig(scenario_id=ScenarioId("s2"), seed=99, robot_count=4, task_count=8),
    )

    assert random.getstate() == global_before
    assert (s1.robots != s2.robots) or (s1.tasks != s2.tasks)


def test_map_configurability_placement_safety_and_station_spawn_policy() -> None:
    warehouse_a = load_map_from_file(EXAMPLE_MAP_PATH)
    warehouse_b = _make_custom_map(width=7, height=3, obstacles=(GridCoord(x=3, y=1),))

    scen_a = generate_scenario(
        warehouse_a,
        ScenarioConfig(
            scenario_id=ScenarioId("scen-a"),
            seed=7,
            robot_count=4,
            task_count=5,
            allow_station_spawns=False,
        ),
    )
    scen_b = generate_scenario(
        warehouse_b,
        ScenarioConfig(
            scenario_id=ScenarioId("scen-b"),
            seed=7,
            robot_count=4,
            task_count=5,
            task_arrival_window_ticks=10,
        ),
    )

    station_coords_a = {
        *(s.position for s in warehouse_a.pickup_stations),
        *(s.position for s in warehouse_a.drop_off_stations),
    }
    spawns_a = [r.initial_position for r in scen_a.robots]
    assert len(set(spawns_a)) == 4
    assert all(warehouse_a.is_traversable(pos) for pos in spawns_a)
    assert all(pos not in station_coords_a for pos in spawns_a)

    spawns_b = [r.initial_position for r in scen_b.robots]
    assert len(set(spawns_b)) == 4
    assert all(warehouse_b.in_bounds(pos) and warehouse_b.is_traversable(pos) for pos in spawns_b)
    assert all(pos != GridCoord(x=3, y=1) for pos in spawns_b)

    pickup_coords_b = {s.position for s in warehouse_b.pickup_stations}
    dropoff_coords_b = {s.position for s in warehouse_b.drop_off_stations}
    assert len({t.task_id for t in scen_b.tasks}) == 5
    for task in scen_b.tasks:
        assert isinstance(task, TaskDefinition)
        assert task.pickup_location in pickup_coords_b
        assert task.drop_off_location in dropoff_coords_b
        assert 0 <= task.created_at_tick <= 10


def test_zero_tasks_and_zero_robots_supported() -> None:
    warehouse = load_map_from_file(EXAMPLE_MAP_PATH)
    scen_zero_tasks = generate_scenario(
        warehouse,
        ScenarioConfig(scenario_id=ScenarioId("idle"), seed=3, robot_count=3, task_count=0),
    )
    assert len(scen_zero_tasks.robots) == 3
    assert scen_zero_tasks.tasks == ()

    # A map without stations can still generate a zero-task fleet inspection scenario.
    stationless = _make_custom_map(include_pickup=False, include_dropoff=False)
    scen_empty = generate_scenario(
        stationless,
        ScenarioConfig(scenario_id=ScenarioId("empty"), seed=0, robot_count=0, task_count=0),
    )
    assert scen_empty.robots == ()
    assert scen_empty.tasks == ()


@pytest.mark.parametrize("bad_seed", [-1, True, False, 1.5, "42"])
def test_invalid_seed_rejected(bad_seed: object) -> None:
    with pytest.raises(ValidationError):
        ScenarioConfig.model_validate(
            {
                "scenario_id": "bad-seed",
                "seed": bad_seed,
                "robot_count": 1,
                "task_count": 1,
            }
        )


@pytest.mark.parametrize("bad_count", [-1, True, False, 2.5])
def test_invalid_counts_and_config_constraints_rejected(bad_count: object) -> None:
    with pytest.raises(ValidationError):
        ScenarioConfig.model_validate(
            {
                "scenario_id": "bad-robots",
                "seed": 0,
                "robot_count": bad_count,
                "task_count": 1,
            }
        )

    with pytest.raises(ValidationError):
        ScenarioConfig.model_validate(
            {
                "scenario_id": "bad-tasks",
                "seed": 0,
                "robot_count": 1,
                "task_count": bad_count,
            }
        )

    with pytest.raises(ValidationError):
        ScenarioConfig(
            scenario_id=ScenarioId("bad-battery"),
            seed=0,
            robot_count=1,
            task_count=0,
            battery_capacity=50.0,
            initial_battery=60.0,
        )

    cfg = ScenarioConfig(scenario_id=ScenarioId("frozen"), seed=0, robot_count=1, task_count=0)
    with pytest.raises(ValidationError):
        cfg.seed = 9

    with pytest.raises(ValidationError):
        ScenarioConfig(
            scenario_id=ScenarioId("bad-prio"),
            seed=0,
            robot_count=1,
            task_count=1,
            max_task_priority=0,
        )

    with pytest.raises(ValidationError):
        ScenarioConfig(
            scenario_id=ScenarioId("bad-thresh"),
            seed=0,
            robot_count=1,
            task_count=0,
            battery_capacity=50.0,
            initial_battery=40.0,
            low_battery_threshold=55.0,
        )


def test_capacity_and_missing_station_failures_produce_no_partial_scenario() -> None:
    warehouse = load_map_from_file(EXAMPLE_MAP_PATH)
    # 5x4 map has 20 cells - 2 obstacles = 18 traversable cells (14 when excluding 4 stations).
    failed: WarehouseScenario | None = None
    with pytest.raises(ScenarioCapacityError, match="eligible spawn cell"):
        failed = generate_scenario(
            warehouse,
            ScenarioConfig(
                scenario_id=ScenarioId("too-many-robots"),
                seed=0,
                robot_count=19,
                task_count=0,
            ),
        )
    assert failed is None

    with pytest.raises(ScenarioCapacityError, match="eligible spawn cell"):
        generate_scenario(
            warehouse,
            ScenarioConfig(
                scenario_id=ScenarioId("too-many-non-station"),
                seed=0,
                robot_count=15,
                task_count=0,
                allow_station_spawns=False,
            ),
        )

    no_pickup = _make_custom_map(include_pickup=False, include_dropoff=True)
    with pytest.raises(ScenarioCapacityError, match="no pickup stations"):
        generate_scenario(
            no_pickup,
            ScenarioConfig(scenario_id=ScenarioId("no-p"), seed=0, robot_count=1, task_count=1),
        )

    no_dropoff = _make_custom_map(include_pickup=True, include_dropoff=False)
    with pytest.raises(ScenarioCapacityError, match="no drop-off stations"):
        generate_scenario(
            no_dropoff,
            ScenarioConfig(scenario_id=ScenarioId("no-d"), seed=0, robot_count=1, task_count=1),
        )

    with pytest.raises(ScenarioGenerationError):
        generate_scenario(
            no_dropoff,
            ScenarioConfig(scenario_id=ScenarioId("base-err"), seed=0, robot_count=1, task_count=1),
        )


def test_scenario_consistency_rejects_tampered_task_or_spawn() -> None:
    warehouse = load_map_from_file(EXAMPLE_MAP_PATH)
    scenario = generate_scenario(
        warehouse,
        ScenarioConfig(scenario_id=ScenarioId("base"), seed=5, robot_count=2, task_count=1),
    )

    bad_task = TaskDefinition(
        task_id=TaskId("task-bad"),
        pickup_location=GridCoord(x=1, y=1),  # not a pickup station
        drop_off_location=warehouse.drop_off_stations[0].position,
    )
    with pytest.raises(ValidationError, match="pickup station"):
        WarehouseScenario.model_validate(
            {
                **scenario.model_dump(),
                "tasks": (bad_task.model_dump(),),
            }
        )

    # Zero-padded deterministic IDs at 10+ fleet/task counts and allow_station_spawns tampering.
    large_map = _make_custom_map(width=6, height=4)
    scen_10 = generate_scenario(
        large_map,
        ScenarioConfig(scenario_id=ScenarioId("scen-10"), seed=5, robot_count=10, task_count=10),
    )
    assert scen_10.robots[0].robot_id == RobotId("robot-01")
    assert scen_10.robots[-1].robot_id == RobotId("robot-10")
    assert scen_10.tasks[0].task_id == TaskId("task-01")
    assert scen_10.tasks[-1].task_id == TaskId("task-10")
    assert len({r.initial_position for r in scen_10.robots}) == 10

    station_spawn_cfg = ScenarioConfig(
        scenario_id=ScenarioId("no-st-spawn"),
        seed=1,
        robot_count=1,
        task_count=0,
        allow_station_spawns=False,
    )
    with pytest.raises(ValidationError, match="station cell"):
        WarehouseScenario(
            scenario_id=ScenarioId("no-st-spawn"),
            seed=1,
            config=station_spawn_cfg,
            warehouse_map=large_map,
            robots=(
                RobotDefinition(
                    robot_id=RobotId("robot-01"),
                    initial_position=large_map.pickup_stations[0].position,
                ),
            ),
            tasks=(),
        )
