"""Unit and integration tests for Roadmap 2.6 robot initialization and runtime world state."""

from __future__ import annotations

import ast
import inspect
import math

import pytest
from pydantic import ValidationError

import edgefleet.simulation.robots as robots_module
import edgefleet.simulation.world as world_module
from edgefleet.domain.events import EventCategory
from edgefleet.domain.geometry import GridCoord, MovementDirection
from edgefleet.domain.identifiers import MapId, ObstacleId, RobotId, ScenarioId, StationId, TaskId
from edgefleet.domain.navigation import Path
from edgefleet.domain.robot import (
    RobotAvailability,
    RobotDefinition,
    RobotHealthStatus,
    SingleCellFootprint,
)
from edgefleet.domain.task import TaskDefinition
from edgefleet.domain.warehouse import (
    Cell,
    CellKind,
    StaticObstacle,
    Station,
    StationType,
    WarehouseMap,
)
from edgefleet.scenarios import ScenarioConfig, generate_scenario
from edgefleet.simulation import (
    AgentDecisionOutput,
    ProposalValidationReport,
    ProposalValidator,
    ProposedAction,
    RejectedAction,
    RobotInitializationError,
    RobotStateUpdate,
    RobotStateUpdateError,
    RuntimeWorldState,
    SimulationEngine,
    SimulationStepError,
    WorldSnapshot,
    WorldStateError,
    initialize_robots,
    initialize_robots_from_scenario,
)


def _build_test_map() -> WarehouseMap:
    """Build a deterministic 5x4 map with an obstacle at (2, 1) and stations at (0,0)/(4,3)."""
    obstacle_coord = GridCoord(x=2, y=1)
    cells = tuple(
        Cell(
            coord=GridCoord(x=x, y=y),
            kind=CellKind.OBSTACLE if (x, y) == (2, 1) else CellKind.TRAVERSABLE,
        )
        for y in range(4)
        for x in range(5)
    )
    return WarehouseMap(
        map_id=MapId("map-test-5x4"),
        width=5,
        height=4,
        cells=cells,
        static_obstacles=(
            StaticObstacle(obstacle_id=ObstacleId("obs-1"), position=obstacle_coord),
        ),
        pickup_stations=(
            Station(
                station_id=StationId("pickup-1"),
                position=GridCoord(x=0, y=0),
                station_type=StationType.PICKUP,
            ),
        ),
        drop_off_stations=(
            Station(
                station_id=StationId("dropoff-1"),
                position=GridCoord(x=4, y=3),
                station_type=StationType.DROPOFF,
            ),
        ),
    )


def _build_two_robot_world() -> RuntimeWorldState:
    warehouse_map = _build_test_map()
    robots = (
        RobotDefinition(
            robot_id=RobotId("robot-02"),
            initial_position=GridCoord(x=2, y=0),
            battery_capacity=100.0,
            initial_battery=80.0,
            low_battery_threshold=20.0,
        ),
        RobotDefinition(
            robot_id=RobotId("robot-01"),
            initial_position=GridCoord(x=0, y=0),
            battery_capacity=120.0,
            initial_battery=90.0,
            low_battery_threshold=25.0,
        ),
    )
    tasks = (
        TaskDefinition(
            task_id=TaskId("task-01"),
            pickup_location=GridCoord(x=0, y=0),
            drop_off_location=GridCoord(x=4, y=3),
            priority=2,
            estimated_work=7.0,
        ),
    )
    return RuntimeWorldState.from_definitions(
        warehouse_map=warehouse_map,
        robots=robots,
        tasks=tasks,
        scenario_id=ScenarioId("scen-test"),
    )


# ---------------------------------------------------------------------------
# Initialization tests
# ---------------------------------------------------------------------------


def test_initialize_empty_and_single_and_multi_robot_fleets() -> None:
    warehouse_map = _build_test_map()

    empty_scenario = generate_scenario(
        warehouse_map,
        ScenarioConfig(scenario_id=ScenarioId("s-empty"), seed=1, robot_count=0, task_count=1),
    )
    assert initialize_robots_from_scenario(empty_scenario) == ()

    one_scenario = generate_scenario(
        warehouse_map,
        ScenarioConfig(scenario_id=ScenarioId("s-one"), seed=2, robot_count=1, task_count=1),
    )
    single_fleet = initialize_robots_from_scenario(one_scenario)
    assert len(single_fleet) == 1
    single = single_fleet[0]
    assert single.robot_id == one_scenario.robots[0].robot_id
    assert single.position == one_scenario.robots[0].initial_position
    assert single.battery_level == one_scenario.robots[0].initial_battery
    assert single.battery_capacity == one_scenario.robots[0].battery_capacity
    assert single.footprint == SingleCellFootprint()
    assert single.health is RobotHealthStatus.HEALTHY
    assert single.availability is RobotAvailability.IDLE
    assert single.current_task_id is None
    assert single.current_path == Path()
    assert single.current_path.is_empty is True
    assert single.state_version == 0
    assert single.updated_at_tick == 0

    # Out-of-order definitions are canonically sorted by ascending RobotId.
    multi = initialize_robots(
        (
            RobotDefinition(robot_id=RobotId("robot-03"), initial_position=GridCoord(x=3, y=0)),
            RobotDefinition(robot_id=RobotId("robot-01"), initial_position=GridCoord(x=0, y=0)),
            RobotDefinition(robot_id=RobotId("robot-02"), initial_position=GridCoord(x=1, y=0)),
        ),
        warehouse_map=warehouse_map,
    )
    assert [r.robot_id for r in multi] == [
        RobotId("robot-01"),
        RobotId("robot-02"),
        RobotId("robot-03"),
    ]


def test_initialize_robots_rejects_invalid_definitions_and_leaves_inputs_unchanged() -> None:
    warehouse_map = _build_test_map()
    scenario = generate_scenario(
        warehouse_map,
        ScenarioConfig(scenario_id=ScenarioId("s-keep"), seed=7, robot_count=2, task_count=2),
    )
    snapshot_before = scenario.model_dump()
    map_before = warehouse_map.model_dump()

    initialized = initialize_robots_from_scenario(scenario)
    assert len(initialized) == 2
    assert scenario.model_dump() == snapshot_before
    assert warehouse_map.model_dump() == map_before

    # Duplicate RobotId
    with pytest.raises(RobotInitializationError, match="Duplicate RobotId"):
        initialize_robots(
            (
                RobotDefinition(robot_id=RobotId("r1"), initial_position=GridCoord(x=0, y=0)),
                RobotDefinition(robot_id=RobotId("r1"), initial_position=GridCoord(x=1, y=0)),
            ),
            warehouse_map=warehouse_map,
        )

    # Duplicate spawn coordinate
    with pytest.raises(RobotInitializationError, match="Duplicate robot spawn cell"):
        initialize_robots(
            (
                RobotDefinition(robot_id=RobotId("r1"), initial_position=GridCoord(x=0, y=0)),
                RobotDefinition(robot_id=RobotId("r2"), initial_position=GridCoord(x=0, y=0)),
            ),
            warehouse_map=warehouse_map,
        )

    # Out-of-bounds spawn
    with pytest.raises(RobotInitializationError, match="out of bounds"):
        initialize_robots(
            (RobotDefinition(robot_id=RobotId("r1"), initial_position=GridCoord(x=5, y=0)),),
            warehouse_map=warehouse_map,
        )

    # Non-traversable obstacle cell spawn
    with pytest.raises(RobotInitializationError, match="non-traversable"):
        initialize_robots(
            (RobotDefinition(robot_id=RobotId("r1"), initial_position=GridCoord(x=2, y=1)),),
            warehouse_map=warehouse_map,
        )

    # Corrupted/unvalidated definition constructed via model_construct (invalid battery)
    broken_def = RobotDefinition.model_construct(
        robot_id=RobotId("r-bad"),
        initial_position=GridCoord(x=0, y=0),
        footprint=SingleCellFootprint(),
        battery_capacity=50.0,
        initial_battery=80.0,
        low_battery_threshold=10.0,
    )
    with pytest.raises(RobotInitializationError, match="Invalid RobotDefinition"):
        initialize_robots((broken_def,), warehouse_map=warehouse_map)

    # Invalid initial_tick (boolean rejected by strict tick validation)
    with pytest.raises(RobotInitializationError, match="Invalid initial_tick"):
        initialize_robots_from_scenario(scenario, initial_tick=True)


# ---------------------------------------------------------------------------
# Position-update tests & collision boundary
# ---------------------------------------------------------------------------


def test_position_updates_and_immutability() -> None:
    world = _build_two_robot_world()
    before_snap = world.snapshot
    before_robot = world.get_robot(RobotId("robot-01"))

    after_snap = world.apply_state_updates(
        (RobotStateUpdate(robot_id=RobotId("robot-01"), position=GridCoord(x=1, y=0)),),
        updated_at_tick=1,
    )
    assert before_snap.get_robot(RobotId("robot-01")).position == GridCoord(x=0, y=0)
    assert before_robot.position == GridCoord(x=0, y=0)
    assert before_robot.state_version == 0

    updated_robot = after_snap.get_robot(RobotId("robot-01"))
    assert updated_robot.position == GridCoord(x=1, y=0)
    assert updated_robot.state_version == 1
    assert updated_robot.updated_at_tick == 1

    # Out-of-bounds and static-obstacle targets rejected, snapshot unchanged.
    for bad_coord in (GridCoord(x=5, y=0), GridCoord(x=0, y=4), GridCoord(x=2, y=1)):
        with pytest.raises(RobotStateUpdateError):
            world.apply_state_updates(
                (RobotStateUpdate(robot_id=RobotId("robot-01"), position=bad_coord),)
            )
    assert world.snapshot == after_snap

    # Negative coordinates rejected at GridCoord creation.
    with pytest.raises(ValidationError):
        GridCoord(x=-1, y=0)

    # Direct frozen snapshot mutation is forbidden.
    with pytest.raises(ValidationError):
        after_snap.sim_tick = 99


def test_cross_robot_duplicate_destination_delegated_to_validator() -> None:
    class _RejectDuplicateDestValidator:
        def validate_proposals(
            self,
            tick: int,
            snapshot: WorldSnapshot,
            proposals: tuple[ProposedAction, ...],
        ) -> ProposalValidationReport:
            _ = (tick, snapshot)
            # Reject all proposals claiming the same target_cell instead of choosing a winner.
            counts: dict[GridCoord | None, int] = {}
            for p in proposals:
                counts[p.target_cell] = counts.get(p.target_cell, 0) + 1
            accepted: list[ProposedAction] = []
            rejected: list[RejectedAction] = []
            for p in proposals:
                if p.target_cell is not None and counts[p.target_cell] > 1:
                    rejected.append(RejectedAction(action=p, reason="duplicate destination"))
                else:
                    accepted.append(p)
            return ProposalValidationReport(
                accepted_actions=tuple(accepted),
                rejected_actions=tuple(rejected),
            )

    class _AllowAllValidator:
        def validate_proposals(
            self,
            tick: int,
            snapshot: WorldSnapshot,
            proposals: tuple[ProposedAction, ...],
        ) -> ProposalValidationReport:
            _ = (tick, snapshot)
            return ProposalValidationReport(accepted_actions=proposals)

    world_reject = _build_two_robot_world()
    proposals = (
        ProposedAction(
            robot_id=RobotId("robot-01"),
            sim_tick=0,
            direction=MovementDirection.EAST,
            target_cell=GridCoord(x=1, y=0),
        ),
        ProposedAction(
            robot_id=RobotId("robot-02"),
            sim_tick=0,
            direction=MovementDirection.WEST,
            target_cell=GridCoord(x=1, y=0),
        ),
    )

    # Missing validator is explicitly rejected.
    with pytest.raises(WorldStateError, match="ProposalValidator"):
        world_reject.validate_and_apply_proposals(
            proposals,
            validator=None,
        )

    # Delegated rejection keeps both robots at their original cells.
    report, outcome = world_reject.validate_and_apply_proposals(
        proposals,
        validator=_RejectDuplicateDestValidator(),
    )
    assert len(report.accepted_actions) == 0
    assert len(report.rejected_actions) == 2
    assert len(outcome.events) == 0
    assert world_reject.get_robot(RobotId("robot-01")).position == GridCoord(x=0, y=0)
    assert world_reject.get_robot(RobotId("robot-02")).position == GridCoord(x=2, y=0)

    # RuntimeWorldState does NOT silently pick a collision winner when validator accepts both.
    world_allow = _build_two_robot_world()
    allow_report, allow_outcome = world_allow.validate_and_apply_proposals(
        proposals,
        validator=_AllowAllValidator(),
    )
    assert len(allow_report.accepted_actions) == 2
    assert len(allow_outcome.events) == 2
    assert world_allow.get_robot(RobotId("robot-01")).position == GridCoord(x=1, y=0)
    assert world_allow.get_robot(RobotId("robot-02")).position == GridCoord(x=1, y=0)


# ---------------------------------------------------------------------------
# Battery tests
# ---------------------------------------------------------------------------


def test_battery_updates_and_boundary_rejections() -> None:
    world = _build_two_robot_world()
    r1 = RobotId("robot-01")  # capacity=120.0, initial=90.0

    # Valid decrease, increase, zero boundary, capacity boundary.
    world.apply_state_updates((RobotStateUpdate(robot_id=r1, battery_level=45.5),))
    assert world.get_robot(r1).battery_level == 45.5

    world.apply_state_updates((RobotStateUpdate(robot_id=r1, battery_level=0.0),))
    assert world.get_robot(r1).battery_level == 0.0

    world.apply_state_updates((RobotStateUpdate(robot_id=r1, battery_level=120.0),))
    assert world.get_robot(r1).battery_level == 120.0

    snap_before_failures = world.snapshot

    # Negative, NaN, Inf, bool, string, and explicit None rejected at RobotStateUpdate.
    for invalid_value in (-0.1, math.nan, math.inf, -math.inf, True, False, "50.0", None):
        with pytest.raises(ValidationError):
            RobotStateUpdate(robot_id=r1, battery_level=invalid_value)  # type: ignore[arg-type]

    # Exceeding configured battery_capacity rejected on state update.
    with pytest.raises(RobotStateUpdateError, match="battery_level must not exceed"):
        world.apply_state_updates((RobotStateUpdate(robot_id=r1, battery_level=120.1),))

    # Reducing battery_capacity below current battery_level also rejected.
    with pytest.raises(RobotStateUpdateError, match="battery_level must not exceed"):
        world.apply_state_updates((RobotStateUpdate(robot_id=r1, battery_capacity=100.0),))

    assert world.snapshot == snap_before_failures


# ---------------------------------------------------------------------------
# Task-reference tests
# ---------------------------------------------------------------------------


def test_task_reference_validation_and_clearing() -> None:
    world = _build_two_robot_world()
    r1 = RobotId("robot-01")
    known_task = TaskId("task-01")
    unknown_task = TaskId("task-does-not-exist")

    # Known task + ASSIGNED availability accepted; unrelated battery update preserves task_id.
    world.apply_state_updates(
        (
            RobotStateUpdate(
                robot_id=r1,
                availability=RobotAvailability.ASSIGNED,
                current_task_id=known_task,
            ),
        )
    )
    assert world.get_robot(r1).current_task_id == known_task

    world.apply_state_updates((RobotStateUpdate(robot_id=r1, battery_level=70.0),))
    assert world.get_robot(r1).current_task_id == known_task
    assert world.get_robot(r1).battery_level == 70.0

    snap_before_errors = world.snapshot

    # Unknown task rejected.
    with pytest.raises(RobotStateUpdateError, match="unknown task"):
        world.apply_state_updates((RobotStateUpdate(robot_id=r1, current_task_id=unknown_task),))

    # Transitioning back to IDLE without clearing current_task_id violates RobotState invariant.
    with pytest.raises(RobotStateUpdateError, match="IDLE robot snapshot"):
        world.apply_state_updates(
            (RobotStateUpdate(robot_id=r1, availability=RobotAvailability.IDLE),)
        )

    assert world.snapshot == snap_before_errors

    # Explicit current_task_id=None clears reference cleanly.
    world.apply_state_updates(
        (
            RobotStateUpdate(
                robot_id=r1,
                availability=RobotAvailability.IDLE,
                current_task_id=None,
            ),
        )
    )
    assert world.get_robot(r1).availability is RobotAvailability.IDLE
    assert world.get_robot(r1).current_task_id is None


# ---------------------------------------------------------------------------
# Path tests
# ---------------------------------------------------------------------------


def test_runtime_path_updates_and_rejections() -> None:
    world = _build_two_robot_world()
    r1 = RobotId("robot-01")
    assert world.get_robot(r1).current_path == Path()

    valid_path = Path(
        waypoints=(
            GridCoord(x=0, y=0),
            GridCoord(x=1, y=0),
            GridCoord(x=1, y=0),
            GridCoord(x=1, y=1),
        ),
        total_cost=2.0,
    )
    world.apply_state_updates((RobotStateUpdate(robot_id=r1, current_path=valid_path),))
    assert world.get_robot(r1).current_path == valid_path

    # Clear back to empty Path().
    world.apply_state_updates((RobotStateUpdate(robot_id=r1, current_path=Path()),))
    assert world.get_robot(r1).current_path.is_empty is True

    snap_before_errors = world.snapshot

    # Discontinuous, diagonal, negative cost, non-finite cost rejected by Path model.
    with pytest.raises(ValidationError):
        Path(waypoints=(GridCoord(x=0, y=0), GridCoord(x=2, y=0)), total_cost=2.0)
    with pytest.raises(ValidationError):
        Path(waypoints=(GridCoord(x=0, y=0), GridCoord(x=1, y=1)), total_cost=1.0)
    with pytest.raises(ValidationError):
        Path(waypoints=(GridCoord(x=0, y=0), GridCoord(x=1, y=0)), total_cost=-1.0)
    with pytest.raises(ValidationError):
        Path(waypoints=(GridCoord(x=0, y=0), GridCoord(x=1, y=0)), total_cost=math.nan)
    with pytest.raises(ValidationError):
        Path(waypoints=(), total_cost=1.0)

    # Path crossing obstacle or out-of-bounds cell rejected by RuntimeWorldState.
    obstacle_path = Path(
        waypoints=(GridCoord(x=2, y=0), GridCoord(x=2, y=1)),
        total_cost=1.0,
    )
    with pytest.raises(RobotStateUpdateError, match="not traversable"):
        world.apply_state_updates((RobotStateUpdate(robot_id=r1, current_path=obstacle_path),))

    oob_path = Path(
        waypoints=(GridCoord(x=4, y=0), GridCoord(x=5, y=0)),
        total_cost=1.0,
    )
    with pytest.raises(RobotStateUpdateError, match="out of bounds"):
        world.apply_state_updates((RobotStateUpdate(robot_id=r1, current_path=oob_path),))

    assert world.snapshot == snap_before_errors


# ---------------------------------------------------------------------------
# Availability and health tests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("availability", list(RobotAvailability))
@pytest.mark.parametrize("health", list(RobotHealthStatus))
def test_all_availability_and_health_combinations_representable_and_distinct(
    availability: RobotAvailability,
    health: RobotHealthStatus,
) -> None:
    world = _build_two_robot_world()
    r1 = RobotId("robot-01")
    task_ref = None if availability is RobotAvailability.IDLE else TaskId("task-01")
    if availability in {RobotAvailability.NAVIGATING, RobotAvailability.BLOCKED}:
        world.apply_state_updates(
            (
                RobotStateUpdate(
                    robot_id=r1,
                    availability=RobotAvailability.ASSIGNED,
                    current_task_id=task_ref,
                ),
            )
        )
    world.apply_state_updates(
        (
            RobotStateUpdate(
                robot_id=r1,
                availability=availability,
                health=health,
                current_task_id=task_ref,
            ),
        )
    )
    state = world.get_robot(r1)
    assert state.availability is availability
    assert state.health is health

    with pytest.raises(ValidationError):
        RobotStateUpdate.model_validate({"robot_id": "robot-01", "availability": "unknown"})
    with pytest.raises(ValidationError):
        RobotStateUpdate.model_validate({"robot_id": "robot-01", "health": "broken"})


# ---------------------------------------------------------------------------
# Atomic batch-update & SimulationEngine integration tests
# ---------------------------------------------------------------------------


def test_atomic_batch_updates_rollback_completely_on_partial_failure() -> None:
    world = _build_two_robot_world()
    initial_snap = world.snapshot

    # Reverse update order produces canonical deterministic RobotId order.
    updated = world.apply_state_updates(
        (
            RobotStateUpdate(
                robot_id=RobotId("robot-02"),
                position=GridCoord(x=3, y=0),
                battery_level=75.0,
            ),
            RobotStateUpdate(
                robot_id=RobotId("robot-01"),
                position=GridCoord(x=1, y=0),
                availability=RobotAvailability.ASSIGNED,
                current_task_id=TaskId("task-01"),
            ),
        ),
        updated_at_tick=1,
    )
    assert [r.robot_id for r in updated.iter_robots()] == [
        RobotId("robot-01"),
        RobotId("robot-02"),
    ]
    assert updated.get_robot(RobotId("robot-01")).position == GridCoord(x=1, y=0)
    assert updated.get_robot(RobotId("robot-02")).position == GridCoord(x=3, y=0)
    assert initial_snap.get_robot(RobotId("robot-01")).position == GridCoord(x=0, y=0)

    # Second update invalid (obstacle cell): entire batch must fail atomically.
    with pytest.raises(RobotStateUpdateError):
        world.apply_state_updates(
            (
                RobotStateUpdate(robot_id=RobotId("robot-01"), battery_level=10.0),
                RobotStateUpdate(robot_id=RobotId("robot-02"), position=GridCoord(x=2, y=1)),
            ),
            updated_at_tick=2,
        )
    assert world.snapshot == updated
    assert world.get_robot(RobotId("robot-01")).battery_level == 90.0

    # Duplicate RobotId in same batch rejected without mutation.
    with pytest.raises(RobotStateUpdateError, match="Duplicate RobotId"):
        world.apply_state_updates(
            (
                RobotStateUpdate(robot_id=RobotId("robot-01"), battery_level=50.0),
                RobotStateUpdate(robot_id=RobotId("robot-01"), battery_level=40.0),
            )
        )
    assert world.snapshot == updated

    # Backward updated_at_tick rejected.
    with pytest.raises(RobotStateUpdateError, match="cannot precede"):
        world.apply_state_updates(
            (RobotStateUpdate(robot_id=RobotId("robot-01"), battery_level=50.0),),
            updated_at_tick=0,
        )
    assert world.snapshot == updated


def test_simulation_engine_integration_with_runtime_world_state() -> None:
    class _FixedEastWaitAgent:
        def __init__(self, robot_id: RobotId, *, wait: bool) -> None:
            self._robot_id = robot_id
            self._wait = wait

        @property
        def robot_id(self) -> RobotId:
            return self._robot_id

        def decide(
            self,
            snapshot: WorldSnapshot,
            inbox: tuple[object, ...],
        ) -> AgentDecisionOutput:
            _ = inbox
            robots_json = snapshot.state["robots"]
            assert isinstance(robots_json, tuple)
            if self._wait:
                return AgentDecisionOutput(
                    proposed_action=ProposedAction(
                        robot_id=self._robot_id,
                        sim_tick=snapshot.sim_tick,
                        direction=MovementDirection.WAIT,
                    )
                )
            return AgentDecisionOutput(
                proposed_action=ProposedAction(
                    robot_id=self._robot_id,
                    sim_tick=snapshot.sim_tick,
                    direction=MovementDirection.EAST,
                )
            )

    class _PassThroughValidator:
        def validate_proposals(
            self,
            tick: int,
            snapshot: WorldSnapshot,
            proposals: tuple[ProposedAction, ...],
        ) -> ProposalValidationReport:
            _ = (tick, snapshot)
            return ProposalValidationReport(accepted_actions=proposals)

    class _FaultyObstacleValidator:
        """Simulates an external validator erroneously accepting an obstacle move."""

        def validate_proposals(
            self,
            tick: int,
            snapshot: WorldSnapshot,
            proposals: tuple[ProposedAction, ...],
        ) -> ProposalValidationReport:
            _ = (tick, snapshot)
            return ProposalValidationReport(accepted_actions=proposals)

    world = _build_two_robot_world()
    validator: ProposalValidator = _PassThroughValidator()
    engine = SimulationEngine(
        world_provider=world,
        proposal_validator=validator,
        state_applicator=world,
        agents=(
            _FixedEastWaitAgent(RobotId("robot-02"), wait=True),
            _FixedEastWaitAgent(RobotId("robot-01"), wait=False),
        ),
    )

    step0 = engine.step()
    assert step0.executed_tick == 0
    assert step0.resulting_tick == 1
    assert world.sim_tick == 1
    assert world.get_robot(RobotId("robot-01")).position == GridCoord(x=1, y=0)
    assert world.get_robot(RobotId("robot-01")).state_version == 1
    assert world.get_robot(RobotId("robot-02")).position == GridCoord(x=2, y=0)
    assert world.get_robot(RobotId("robot-02")).state_version == 1
    assert {e.category for e in step0.emitted_events} == {
        EventCategory.ROBOT_MOVED,
        EventCategory.ROBOT_WAITED,
    }

    # Verify Stage 5 world layer still blocks impossible obstacle entry if a validator misses it.
    bad_world = RuntimeWorldState.from_definitions(
        warehouse_map=_build_test_map(),
        robots=(
            RobotDefinition(robot_id=RobotId("robot-01"), initial_position=GridCoord(x=1, y=1)),
        ),
    )
    bad_engine = SimulationEngine(
        world_provider=bad_world,
        proposal_validator=_FaultyObstacleValidator(),
        state_applicator=bad_world,
        agents=(_FixedEastWaitAgent(RobotId("robot-01"), wait=False),),  # (1,1) EAST -> (2,1) obs
    )
    with pytest.raises(SimulationStepError) as exc_info:
        bad_engine.step()
    assert exc_info.value.stage.value == "atomic_application"
    assert bad_world.sim_tick == 0
    assert bad_world.get_robot(RobotId("robot-01")).position == GridCoord(x=1, y=1)


# ---------------------------------------------------------------------------
# Determinism and wall-clock/random isolation tests
# ---------------------------------------------------------------------------


def test_determinism_and_no_wall_clock_or_global_random() -> None:
    warehouse_map = _build_test_map()
    cfg = ScenarioConfig(scenario_id=ScenarioId("det-scen"), seed=42, robot_count=3, task_count=2)

    s1 = generate_scenario(warehouse_map, cfg)
    s2 = generate_scenario(warehouse_map, cfg)
    w1 = RuntimeWorldState.from_scenario(s1)
    w2 = RuntimeWorldState.from_scenario(s2)

    assert w1.snapshot == w2.snapshot
    assert w1.snapshot.to_json_state() == w2.snapshot.to_json_state()

    updates = (
        RobotStateUpdate(
            robot_id=RobotId("robot-01"),
            battery_level=65.0,
            availability=RobotAvailability.ASSIGNED,
            current_task_id=TaskId("task-01"),
            current_path=Path(
                waypoints=(s1.robots[0].initial_position,),
                total_cost=0.0,
            ),
        ),
    )
    assert w1.apply_state_updates(updates, updated_at_tick=1) == w2.apply_state_updates(
        updates, updated_at_tick=1
    )

    forbidden_modules = {"time", "datetime", "random"}
    for mod in (robots_module, world_module):
        tree = ast.parse(inspect.getsource(mod))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name.split(".")[0] not in forbidden_modules
            elif isinstance(node, ast.ImportFrom) and node.module is not None:
                assert node.module.split(".")[0] not in forbidden_modules


def test_snapshot_json_state_includes_immutable_warehouse_map_and_stations() -> None:
    warehouse_map = _build_test_map()
    cfg = ScenarioConfig(scenario_id=ScenarioId("snap-map"), seed=7, robot_count=2, task_count=1)
    scenario = generate_scenario(warehouse_map, cfg)
    world = RuntimeWorldState.from_scenario(scenario, initial_tick=2)

    json_state = world.snapshot.to_json_state()
    assert json_state["map_id"] == warehouse_map.map_id.root
    assert json_state["width"] == warehouse_map.width
    assert json_state["height"] == warehouse_map.height
    assert json_state["sim_tick"] == 2

    from collections.abc import Mapping

    from edgefleet.domain.identifiers import FrozenJsonMap

    serialized_map = json_state["warehouse_map"]
    assert isinstance(serialized_map, FrozenJsonMap)
    assert serialized_map["map_id"] == warehouse_map.map_id.root
    assert serialized_map["width"] == warehouse_map.width
    assert serialized_map["height"] == warehouse_map.height

    cells = serialized_map["cells"]
    assert isinstance(cells, tuple)
    assert len(cells) == warehouse_map.width * warehouse_map.height
    cell_coords = []
    for c in cells:
        assert isinstance(c, Mapping)
        cell_coords.append((c["y"], c["x"]))
    assert cell_coords == sorted(cell_coords)
    obstacles = serialized_map["static_obstacles"]
    pickups = serialized_map["pickup_stations"]
    dropoffs = serialized_map["drop_off_stations"]
    assert isinstance(obstacles, tuple)
    assert isinstance(pickups, tuple)
    assert isinstance(dropoffs, tuple)
    assert len(obstacles) == len(warehouse_map.static_obstacles)
    assert len(pickups) == len(warehouse_map.pickup_stations)
    saved_dropoffs = len(warehouse_map.drop_off_stations)
    assert len(dropoffs) == saved_dropoffs


def test_runtime_robot_availability_lifecycle_and_atomic_batch_rejection() -> None:
    world_a = _build_two_robot_world()
    world_b = _build_two_robot_world()
    r1 = RobotId("robot-01")
    r2 = RobotId("robot-02")
    task_id = TaskId("task-01")

    lifecycle_steps = (
        (1, RobotAvailability.ASSIGNED, task_id, RobotHealthStatus.HEALTHY),
        (2, RobotAvailability.NAVIGATING, task_id, RobotHealthStatus.HEALTHY),
        (3, RobotAvailability.BLOCKED, task_id, RobotHealthStatus.DEGRADED),
        (4, RobotAvailability.NAVIGATING, task_id, RobotHealthStatus.HEALTHY),
        (5, RobotAvailability.CHARGING, None, RobotHealthStatus.LOW_BATTERY),
        (6, RobotAvailability.FAILED, None, RobotHealthStatus.FAILED),
        (7, RobotAvailability.OFFLINE, None, RobotHealthStatus.FAILED),
        (8, RobotAvailability.IDLE, None, RobotHealthStatus.HEALTHY),
    )

    for world in (world_a, world_b):
        for tick, target_avail, target_task, target_health in lifecycle_steps:
            world.apply_state_updates(
                (
                    RobotStateUpdate(
                        robot_id=r1,
                        availability=target_avail,
                        current_task_id=target_task,
                        health=target_health,
                    ),
                ),
                updated_at_tick=tick,
            )
        # Same-state position/battery update remains allowed without raising transition error.
        world.apply_state_updates(
            (
                RobotStateUpdate(
                    robot_id=r1,
                    availability=RobotAvailability.IDLE,
                    battery_level=95.0,
                ),
            ),
            updated_at_tick=9,
        )

    assert world_a.snapshot == world_b.snapshot
    assert world_a.snapshot.to_json_state() == world_b.snapshot.to_json_state()
    final_r1 = world_a.get_robot(r1)
    assert final_r1.availability is RobotAvailability.IDLE
    assert final_r1.state_version == len(lifecycle_steps) + 1
    assert final_r1.updated_at_tick == 9
    assert final_r1.battery_level == 95.0

    # Illegal transition on one robot in a multi-robot batch must leave all robots untouched.
    world_a.apply_state_updates(
        (RobotStateUpdate(robot_id=r2, availability=RobotAvailability.OFFLINE),),
        updated_at_tick=10,
    )
    snap_before_bad_batch = world_a.snapshot
    with pytest.raises(RobotStateUpdateError, match="cannot transition availability"):
        world_a.apply_state_updates(
            (
                RobotStateUpdate(
                    robot_id=r1,
                    availability=RobotAvailability.NAVIGATING,
                    current_task_id=task_id,
                ),
            ),
            updated_at_tick=11,
        )
    assert world_a.snapshot == snap_before_bad_batch

    with pytest.raises(RobotStateUpdateError, match="cannot transition availability"):
        world_a.apply_state_updates(
            (
                RobotStateUpdate(robot_id=r1, battery_level=88.0),
                RobotStateUpdate(
                    robot_id=r2,
                    availability=RobotAvailability.ASSIGNED,
                    current_task_id=task_id,
                ),
            ),
            updated_at_tick=11,
        )
    assert world_a.snapshot == snap_before_bad_batch
