"""Unit and integration tests for Roadmap 2.7 runtime task initialization and world state."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from edgefleet.domain.geometry import GridCoord
from edgefleet.domain.identifiers import MapId, RobotId, ScenarioId, StationId, TaskId
from edgefleet.domain.robot import RobotAvailability, RobotState
from edgefleet.domain.task import (
    TaskDefinition,
    TaskState,
    TaskStatus,
    initialize_task_state,
)
from edgefleet.domain.warehouse import Cell, CellKind, Station, StationType, WarehouseMap
from edgefleet.scenarios import ScenarioConfig, generate_scenario
from edgefleet.simulation import (
    RuntimeWorldSnapshot,
    RuntimeWorldState,
    TaskInitializationError,
    WorldStateError,
    initialize_tasks,
    initialize_tasks_from_scenario,
)


def _build_map() -> WarehouseMap:
    cells = tuple(
        Cell(coord=GridCoord(x=x, y=y), kind=CellKind.TRAVERSABLE)
        for y in range(3)
        for x in range(4)
    )
    return WarehouseMap(
        map_id=MapId("task-test-map"),
        width=4,
        height=3,
        cells=cells,
        pickup_stations=(
            Station(
                station_id=StationId("p1"),
                position=GridCoord(x=0, y=0),
                station_type=StationType.PICKUP,
            ),
        ),
        drop_off_stations=(
            Station(
                station_id=StationId("d1"),
                position=GridCoord(x=3, y=2),
                station_type=StationType.DROPOFF,
            ),
        ),
    )


def test_initialize_tasks_empty_deterministic_and_sorted() -> None:
    warehouse_map = _build_map()
    assert initialize_tasks(()) == ()

    empty_scen = generate_scenario(
        warehouse_map,
        ScenarioConfig(scenario_id=ScenarioId("s-empty-t"), seed=1, robot_count=1, task_count=0),
    )
    assert initialize_tasks_from_scenario(empty_scen) == ()
    empty_world = RuntimeWorldState.from_scenario(empty_scen)
    assert empty_world.tasks == ()

    t2 = TaskDefinition(
        task_id=TaskId("task-02"),
        pickup_location=GridCoord(x=0, y=0),
        drop_off_location=GridCoord(x=3, y=2),
        created_at_tick=4,
    )
    t1 = TaskDefinition(
        task_id=TaskId("task-01"),
        pickup_location=GridCoord(x=0, y=0),
        drop_off_location=GridCoord(x=3, y=2),
        created_at_tick=0,
    )
    states = initialize_tasks((t2, t1))
    assert [s.task_id for s in states] == [TaskId("task-01"), TaskId("task-02")]
    assert states[0].status is TaskStatus.CREATED
    assert states[0].created_at_tick == 0
    assert states[0].updated_at_tick == 0
    assert states[1].created_at_tick == 4
    assert states[1].updated_at_tick == 4
    assert initialize_tasks((t2, t1)) == initialize_tasks((t1, t2))


def test_initialize_tasks_rejects_duplicates_and_invalid_definitions() -> None:
    t1 = TaskDefinition(
        task_id=TaskId("task-01"),
        pickup_location=GridCoord(x=0, y=0),
        drop_off_location=GridCoord(x=3, y=2),
    )
    with pytest.raises(TaskInitializationError, match="Duplicate TaskId"):
        initialize_tasks((t1, t1))

    broken = TaskDefinition.model_construct(
        task_id=TaskId("task-bad"),
        pickup_location=GridCoord(x=0, y=0),
        drop_off_location=GridCoord(x=3, y=2),
        priority=1,
        estimated_work=-2.0,
        created_at_tick=0,
    )
    with pytest.raises(TaskInitializationError, match="Invalid TaskDefinition"):
        initialize_tasks((broken,))


def test_runtime_world_task_lookup_iteration_and_integrity() -> None:
    warehouse_map = _build_map()
    scenario = generate_scenario(
        warehouse_map,
        ScenarioConfig(
            scenario_id=ScenarioId("scen-tasks"),
            seed=9,
            robot_count=2,
            task_count=3,
            task_arrival_window_ticks=5,
        ),
    )
    world = RuntimeWorldState.from_scenario(scenario)
    assert len(world.tasks) == 3
    assert [t.task_id for t in world.iter_tasks()] == [
        TaskId("task-01"),
        TaskId("task-02"),
        TaskId("task-03"),
    ]
    for defn in scenario.tasks:
        runtime_task = world.get_task(defn.task_id)
        assert runtime_task.status is TaskStatus.CREATED
        assert runtime_task.created_at_tick == defn.created_at_tick
        assert runtime_task.updated_at_tick == defn.created_at_tick
        assert runtime_task.assigned_robot_id is None
        assert world.snapshot.get_task_definition(defn.task_id) == defn

    assert world.find_task(TaskId("missing")) is None
    with pytest.raises(WorldStateError, match="Unknown TaskId"):
        world.get_task(TaskId("missing"))

    json_state = world.capture_world_state(0)
    serialized_tasks = json_state["task_states"]
    assert isinstance(serialized_tasks, tuple)
    assert len(serialized_tasks) == 3

    # Missing TaskDefinition for a provided TaskState rejected.
    t_def = scenario.tasks[0]
    r_def = scenario.robots[0]
    with pytest.raises(ValidationError, match="no matching TaskDefinition"):
        RuntimeWorldSnapshot(
            warehouse_map=warehouse_map,
            robots=(
                RobotState(
                    robot_id=r_def.robot_id,
                    position=r_def.initial_position,
                    battery_level=100.0,
                ),
            ),
            task_definitions=(t_def,),
            task_states=(
                initialize_task_state(t_def),
                TaskState(task_id=TaskId("extra-task")),
            ),
        )

    # Mismatched explicit empty task_states rejected when task_definitions exist.
    with pytest.raises(ValidationError, match="requires one TaskState per TaskDefinition"):
        RuntimeWorldSnapshot(
            warehouse_map=warehouse_map,
            robots=(),
            task_definitions=(t_def,),
            task_states=(),
        )

    # TaskState referencing unknown robot rejected.
    with pytest.raises(ValidationError, match="unknown robot"):
        RuntimeWorldSnapshot(
            warehouse_map=warehouse_map,
            robots=(),
            task_definitions=(t_def,),
            task_states=(
                TaskState(
                    task_id=t_def.task_id,
                    status=TaskStatus.ASSIGNED,
                    assigned_robot_id=RobotId("ghost"),
                    created_at_tick=t_def.created_at_tick,
                    updated_at_tick=t_def.created_at_tick,
                ),
            ),
        )

    # Duplicate/conflicting task ownership across two robots rejected.
    r1 = RobotState(
        robot_id=RobotId("robot-01"),
        position=GridCoord(x=0, y=0),
        battery_level=100.0,
        availability=RobotAvailability.ASSIGNED,
        current_task_id=t_def.task_id,
    )
    r2 = RobotState(
        robot_id=RobotId("robot-02"),
        position=GridCoord(x=1, y=0),
        battery_level=100.0,
        availability=RobotAvailability.ASSIGNED,
        current_task_id=t_def.task_id,
    )
    with pytest.raises(ValidationError, match="Conflicting assignment"):
        RuntimeWorldSnapshot(
            warehouse_map=warehouse_map,
            robots=(r1, r2),
            task_definitions=(t_def,),
        )
