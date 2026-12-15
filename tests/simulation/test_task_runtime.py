"""Unit and integration tests for Roadmap 2.7 runtime task initialization and world state."""

from __future__ import annotations

import ast
import inspect

import pytest
from pydantic import ValidationError

import edgefleet.domain.task as task_domain_module
import edgefleet.simulation.tasks as task_runtime_module
from edgefleet.domain.events import EventCategory
from edgefleet.domain.geometry import GridCoord, MovementDirection
from edgefleet.domain.identifiers import (
    ClaimId,
    MapId,
    RobotId,
    ScenarioId,
    StationId,
    TaskId,
)
from edgefleet.domain.robot import RobotAvailability, RobotState
from edgefleet.domain.task import (
    TaskDefinition,
    TaskLifecycleError,
    TaskState,
    TaskStatus,
    initialize_task_state,
)
from edgefleet.domain.warehouse import Cell, CellKind, Station, StationType, WarehouseMap
from edgefleet.scenarios import ScenarioConfig, generate_scenario
from edgefleet.simulation import (
    AgentDecisionOutput,
    EventDraft,
    ProposalValidationReport,
    ProposedAction,
    RobotStateUpdate,
    RuntimeWorldSnapshot,
    RuntimeWorldState,
    ScheduledEvent,
    SimulationEngine,
    TaskInitializationError,
    TaskStateUpdateError,
    TaskTransitionCommand,
    WorldSnapshot,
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


def test_atomic_task_lifecycle_and_robot_release_flow() -> None:
    warehouse_map = _build_map()
    scenario = generate_scenario(
        warehouse_map,
        ScenarioConfig(
            scenario_id=ScenarioId("scen-flow"),
            seed=11,
            robot_count=2,
            task_count=2,
            task_arrival_window_ticks=0,
        ),
    )
    world = RuntimeWorldState.from_scenario(scenario)
    snap0 = world.snapshot
    t1 = TaskId("task-01")
    t2 = TaskId("task-02")
    r1 = RobotId("robot-01")
    r2 = RobotId("robot-02")

    res_assign = world.assign_task(
        t1,
        robot_id=r1,
        at_tick=0,
        ownership_epoch=1,
        claim_id=ClaimId("claim-01"),
    )
    assert snap0.get_task(t1).status is TaskStatus.CREATED
    assert snap0.get_robot(r1).current_task_id is None
    assert res_assign.updated_tasks[0].status is TaskStatus.ASSIGNED
    assert world.get_task(t1).assigned_robot_id == r1
    assert world.get_robot(r1).availability is RobotAvailability.ASSIGNED
    assert world.get_robot(r1).current_task_id == t1
    assert len(res_assign.events) == 1
    assert res_assign.events[0].category is EventCategory.TASK_UPDATED
    assert res_assign.events[0].data["to_status"] == "assigned"

    world.transition_task(t1, target_status=TaskStatus.ACCEPTED, at_tick=1)
    assert world.get_task(t1).status is TaskStatus.ACCEPTED
    assert world.get_robot(r1).current_task_id == t1

    world.transition_task(t1, target_status=TaskStatus.IN_PROGRESS, at_tick=2)
    assert world.get_task(t1).status is TaskStatus.IN_PROGRESS
    assert world.get_robot(r1).availability is RobotAvailability.NAVIGATING

    res_done = world.transition_task(t1, target_status=TaskStatus.COMPLETED, at_tick=5)
    assert res_done.events[0].data["from_status"] == "in_progress"
    assert res_done.events[0].data["to_status"] == "completed"
    # Task retains assigned_robot_id & ownership metadata for audit history, while robot is freed.
    completed_task = world.get_task(t1)
    assert completed_task.status is TaskStatus.COMPLETED
    assert completed_task.assigned_robot_id == r1
    assert completed_task.ownership_epoch == 1
    assert completed_task.claim_id == ClaimId("claim-01")
    released_robot = world.get_robot(r1)
    assert released_robot.availability is RobotAvailability.IDLE
    assert released_robot.current_task_id is None
    assert released_robot.updated_at_tick == 5

    # Newly idle robot can explicitly accept another task; terminal task cannot re-enter active use.
    world.assign_task(t2, robot_id=r1, at_tick=6)
    assert world.get_task(t2).assigned_robot_id == r1
    assert world.get_robot(r1).current_task_id == t2

    # Terminal task cannot be attached via direct RobotStateUpdate either.
    with pytest.raises(WorldStateError, match="Terminal task"):
        world.apply_state_updates(
            (
                RobotStateUpdate(
                    robot_id=r2,
                    availability=RobotAvailability.ASSIGNED,
                    current_task_id=t1,
                ),
            )
        )


def test_failure_cancellation_and_atomic_batch_rollback() -> None:
    warehouse_map = _build_map()
    tasks = (
        TaskDefinition(
            task_id=TaskId("task-01"),
            pickup_location=GridCoord(x=0, y=0),
            drop_off_location=GridCoord(x=3, y=2),
            created_at_tick=0,
        ),
        TaskDefinition(
            task_id=TaskId("task-02"),
            pickup_location=GridCoord(x=0, y=0),
            drop_off_location=GridCoord(x=3, y=2),
            created_at_tick=4,
        ),
    )
    scenario = generate_scenario(
        warehouse_map,
        ScenarioConfig(scenario_id=ScenarioId("s-rb"), seed=3, robot_count=2, task_count=0),
    )
    world = RuntimeWorldState.from_definitions(
        warehouse_map=warehouse_map,
        robots=scenario.robots,
        tasks=tasks,
    )
    r1 = RobotId("robot-01")
    r2 = RobotId("robot-02")
    t1 = TaskId("task-01")
    t2 = TaskId("task-02")

    # Cannot transition task-02 before its created_at_tick=4.
    before_fail = world.snapshot
    with pytest.raises(TaskLifecycleError, match="before created_at_tick=4"):
        world.assign_task(t2, robot_id=r1, at_tick=2)
    assert world.snapshot == before_fail

    # Unknown robot, unknown task, non-IDLE robot rejected without mutation.
    with pytest.raises(TaskStateUpdateError, match="unknown robot"):
        world.assign_task(t1, robot_id=RobotId("ghost-robot"), at_tick=0)
    with pytest.raises(TaskStateUpdateError, match="Unknown TaskId"):
        world.assign_task(TaskId("ghost-task"), robot_id=r1, at_tick=0)

    world.apply_state_updates(
        (RobotStateUpdate(robot_id=r2, availability=RobotAvailability.CHARGING),)
    )
    with pytest.raises(TaskStateUpdateError, match="must be IDLE"):
        world.assign_task(t1, robot_id=r2, at_tick=0)

    # Failed batch (valid assignment + conflicting second assignment) rolls back completely.
    snap_pre_batch = world.snapshot
    with pytest.raises(TaskStateUpdateError, match=r"already held|already holds|must be IDLE"):
        world.apply_task_transitions(
            (
                TaskTransitionCommand.from_args(
                    task_id=t1,
                    target_status=TaskStatus.ASSIGNED,
                    assigned_robot_id=r1,
                    at_tick=4,
                ),
                TaskTransitionCommand.from_args(
                    task_id=t2,
                    target_status=TaskStatus.ASSIGNED,
                    assigned_robot_id=r1,
                    at_tick=4,
                ),
            )
        )
    assert world.snapshot == snap_pre_batch
    assert world.get_task(t1).status is TaskStatus.CREATED
    assert world.get_task(t2).status is TaskStatus.CREATED
    assert world.get_robot(r1).current_task_id is None

    # Duplicate TaskId in same batch rejected atomically.
    with pytest.raises(TaskStateUpdateError, match="Duplicate TaskId"):
        world.apply_task_transitions(
            (
                TaskTransitionCommand.from_args(
                    task_id=t1,
                    target_status=TaskStatus.ASSIGNED,
                    assigned_robot_id=r1,
                    at_tick=0,
                ),
                TaskTransitionCommand.from_args(
                    task_id=t1,
                    target_status=TaskStatus.ACCEPTED,
                    at_tick=0,
                ),
            )
        )
    assert world.snapshot == snap_pre_batch

    # Assign and fail task with robot marked FAILED, plus unassigned cancellation of task-02.
    world.assign_task(t1, robot_id=r1, at_tick=1)
    world.transition_task(
        t1,
        target_status=TaskStatus.FAILED,
        at_tick=2,
        robot_availability=RobotAvailability.FAILED,
    )
    assert world.get_task(t1).status is TaskStatus.FAILED
    assert world.get_task(t1).assigned_robot_id == r1
    assert world.get_robot(r1).availability is RobotAvailability.FAILED
    assert world.get_robot(r1).current_task_id is None

    world.transition_task(t2, target_status=TaskStatus.CANCELLED, at_tick=5)
    assert world.get_task(t2).status is TaskStatus.CANCELLED
    assert world.get_task(t2).assigned_robot_id is None


def test_task_lifecycle_events_emit_through_simulation_engine_stage6() -> None:
    warehouse_map = _build_map()
    scenario = generate_scenario(
        warehouse_map,
        ScenarioConfig(scenario_id=ScenarioId("scen-evt"), seed=5, robot_count=1, task_count=1),
    )
    world = RuntimeWorldState.from_scenario(scenario)
    r1 = RobotId("robot-01")
    t1 = TaskId("task-01")

    class _TaskEventInjector:
        def inject_events(
            self,
            tick: int,
            events: tuple[ScheduledEvent, ...],
        ) -> tuple[EventDraft, ...]:
            _ = events
            outcome = world.assign_task(t1, robot_id=r1, at_tick=tick)
            return outcome.events

    class _WaitAgent:
        robot_id = r1

        def decide(
            self,
            snapshot: WorldSnapshot,
            inbox: tuple[object, ...],
        ) -> AgentDecisionOutput:
            _ = inbox
            assert snapshot.state["task_states"]
            return AgentDecisionOutput(
                proposed_action=ProposedAction(
                    robot_id=self.robot_id,
                    sim_tick=snapshot.sim_tick,
                    direction=MovementDirection.WAIT,
                )
            )

    class _AcceptValidator:
        def validate_proposals(
            self,
            tick: int,
            snapshot: WorldSnapshot,
            proposals: tuple[ProposedAction, ...],
        ) -> ProposalValidationReport:
            _ = (tick, snapshot)
            return ProposalValidationReport(accepted_actions=proposals)

    engine = SimulationEngine(
        world_provider=world,
        proposal_validator=_AcceptValidator(),
        state_applicator=world,
        agents=(_WaitAgent(),),
        event_injector=_TaskEventInjector(),
    )

    step0 = engine.step()
    assert step0.executed_tick == 0
    assert step0.resulting_tick == 1
    assert world.get_task(t1).status is TaskStatus.ASSIGNED
    assert world.get_robot(r1).current_task_id == t1

    task_events = [e for e in step0.emitted_events if e.category is EventCategory.TASK_UPDATED]
    assert len(task_events) == 1
    assert task_events[0].sim_tick == 0
    assert task_events[0].entity_id == "task-01"
    assert task_events[0].data["to_status"] == "assigned"
    assert task_events[0].data["assigned_robot_id"] == "robot-01"
    assert [e.sequence_id for e in step0.emitted_events] == [0, 1]


def test_task_lifecycle_determinism_and_no_wall_clock_imports() -> None:
    warehouse_map = _build_map()
    cfg = ScenarioConfig(scenario_id=ScenarioId("det-t"), seed=19, robot_count=2, task_count=2)
    w1 = RuntimeWorldState.from_scenario(generate_scenario(warehouse_map, cfg))
    w2 = RuntimeWorldState.from_scenario(generate_scenario(warehouse_map, cfg))

    for w in (w1, w2):
        w.assign_task(TaskId("task-01"), robot_id=RobotId("robot-01"), at_tick=0)
        w.transition_task(TaskId("task-01"), target_status=TaskStatus.ACCEPTED, at_tick=1)
        w.transition_task(TaskId("task-01"), target_status=TaskStatus.IN_PROGRESS, at_tick=2)
        w.transition_task(TaskId("task-01"), target_status=TaskStatus.COMPLETED, at_tick=3)

    assert w1.snapshot == w2.snapshot
    assert w1.snapshot.to_json_state() == w2.snapshot.to_json_state()

    forbidden = {"time", "datetime", "random"}
    for mod in (task_domain_module, task_runtime_module):
        tree = ast.parse(inspect.getsource(mod))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name.split(".")[0] not in forbidden
            elif isinstance(node, ast.ImportFrom) and node.module is not None:
                assert node.module.split(".")[0] not in forbidden


def test_task_transition_command_validation_and_multi_task_batch_atomicity() -> None:
    for bad_payload in (
        {"task_id": TaskId("t1"), "target_status": TaskStatus.ASSIGNED, "at_tick": -1},
        {"task_id": TaskId("t1"), "target_status": TaskStatus.ASSIGNED, "at_tick": True},
        {"task_id": TaskId("t1"), "target_status": TaskStatus.ASSIGNED, "at_tick": None},
        {"task_id": TaskId("t1"), "target_status": TaskStatus.ASSIGNED, "ownership_epoch": -1},
    ):
        with pytest.raises(ValidationError):
            TaskTransitionCommand.model_validate(bad_payload)

    warehouse_map = _build_map()
    scenario = generate_scenario(
        warehouse_map,
        ScenarioConfig(scenario_id=ScenarioId("multi-batch"), seed=8, robot_count=2, task_count=2),
    )
    world = RuntimeWorldState.from_scenario(scenario)
    r1, r2 = RobotId("robot-01"), RobotId("robot-02")
    t1, t2 = TaskId("task-01"), TaskId("task-02")

    world.assign_task(t1, robot_id=r1, at_tick=0)
    world.transition_task(t1, target_status=TaskStatus.ACCEPTED, at_tick=1)
    world.transition_task(t1, target_status=TaskStatus.IN_PROGRESS, at_tick=2)

    # Atomically complete task-01 on robot-01 while assigning task-02 to robot-02.
    batch_res = world.apply_task_transitions(
        (
            TaskTransitionCommand.from_args(
                task_id=t1,
                target_status=TaskStatus.COMPLETED,
                at_tick=3,
            ),
            TaskTransitionCommand.from_args(
                task_id=t2,
                target_status=TaskStatus.ASSIGNED,
                assigned_robot_id=r2,
                at_tick=3,
            ),
        )
    )
    assert len(batch_res.events) == 2
    assert world.get_task(t1).status is TaskStatus.COMPLETED
    assert world.get_robot(r1).current_task_id is None
    assert world.get_task(t2).status is TaskStatus.ASSIGNED
    assert world.get_robot(r2).current_task_id == t2


def test_task_runtime_enforces_robot_lifecycle_transitions_and_atomic_rollback() -> None:
    warehouse_map = _build_map()
    scenario = generate_scenario(
        warehouse_map,
        ScenarioConfig(scenario_id=ScenarioId("task-life"), seed=13, robot_count=2, task_count=2),
    )
    world = RuntimeWorldState.from_scenario(scenario)
    r1, r2 = RobotId("robot-01"), RobotId("robot-02")
    t1, t2 = TaskId("task-01"), TaskId("task-02")

    # Disallowed coupled override (IDLE -> NAVIGATING) rejected atomically.
    snap0 = world.snapshot
    with pytest.raises(TaskStateUpdateError, match="cannot transition availability"):
        world.transition_task(
            t1,
            target_status=TaskStatus.ASSIGNED,
            at_tick=0,
            assigned_robot_id=r1,
            robot_availability=RobotAvailability.NAVIGATING,
        )
    assert world.snapshot == snap0

    # Valid assignment -> accepted -> in_progress -> blocked -> navigating -> completed release.
    world.assign_task(t1, robot_id=r1, at_tick=0)
    world.transition_task(t1, target_status=TaskStatus.ACCEPTED, at_tick=1)
    world.transition_task(t1, target_status=TaskStatus.IN_PROGRESS, at_tick=2)
    assert world.get_robot(r1).availability is RobotAvailability.NAVIGATING

    world.apply_state_updates(
        (RobotStateUpdate(robot_id=r1, availability=RobotAvailability.BLOCKED),),
        updated_at_tick=3,
    )
    assert world.get_robot(r1).availability is RobotAvailability.BLOCKED

    # Recover blocked -> navigating via coupled update, then fail task while robot already FAILED.
    world.apply_state_updates(
        (RobotStateUpdate(robot_id=r1, availability=RobotAvailability.NAVIGATING),),
        updated_at_tick=4,
    )
    world.apply_state_updates(
        (RobotStateUpdate(robot_id=r1, availability=RobotAvailability.FAILED),),
        updated_at_tick=5,
    )
    assert world.get_robot(r1).current_task_id == t1

    # Disallowed terminal release override (FAILED -> NAVIGATING) rejected atomically.
    snap_before_bad_release = world.snapshot
    with pytest.raises(TaskStateUpdateError, match="cannot transition availability"):
        world.transition_task(
            t1,
            target_status=TaskStatus.FAILED,
            at_tick=6,
            robot_availability=RobotAvailability.NAVIGATING,
        )
    assert world.snapshot == snap_before_bad_release

    # Terminal release when robot is already FAILED preserves FAILED while clearing current_task_id.
    world.transition_task(t1, target_status=TaskStatus.FAILED, at_tick=6)
    assert world.get_task(t1).status is TaskStatus.FAILED
    assert world.get_robot(r1).availability is RobotAvailability.FAILED
    assert world.get_robot(r1).current_task_id is None

    # Cancelled/completed batch with BLOCKED robot releases back to IDLE cleanly.
    world.assign_task(t2, robot_id=r2, at_tick=6)
    world.transition_task(t2, target_status=TaskStatus.ACCEPTED, at_tick=7)
    world.apply_state_updates(
        (RobotStateUpdate(robot_id=r2, availability=RobotAvailability.BLOCKED),),
        updated_at_tick=8,
    )
    world.transition_task(t2, target_status=TaskStatus.CANCELLED, at_tick=9)
    assert world.get_robot(r2).availability is RobotAvailability.IDLE
    assert world.get_robot(r2).current_task_id is None
