"""Tests for LocalIntentProposalPolicy and planner-free robot decision cycles (Roadmap 3.6)."""

from __future__ import annotations

import ast
import inspect

import pytest

import edgefleet.agents.policies as policies_module
from edgefleet.agents import (
    AgentDecisionError,
    AgentDecisionPolicy,
    CellOccupancyStatus,
    DefaultWaitPolicy,
    IntentStatus,
    LocalIntent,
    LocalIntentProposalPolicy,
    LocalPerception,
    LocalStateSnapshot,
    PerceivedCell,
    PerceptionConfig,
    RobotAgent,
)
from edgefleet.domain.geometry import GridCoord, MovementDirection
from edgefleet.domain.identifiers import MapId, RobotId, TaskId
from edgefleet.domain.navigation import Path
from edgefleet.domain.robot import RobotAvailability, RobotHealthStatus, RobotState
from edgefleet.domain.warehouse import Cell, CellKind, WarehouseMap
from edgefleet.simulation import (
    AgentDecisionOutput,
    ProposalValidationReport,
    ProposedAction,
    RuntimeWorldSnapshot,
    RuntimeWorldState,
    SimulationEngine,
    SimulationStage,
    WorldSnapshot,
)


def _make_robot_state(
    robot_id: str = "robot-1",
    *,
    x: int = 2,
    y: int = 2,
    availability: RobotAvailability = RobotAvailability.NAVIGATING,
    task_id: str | None = None,
    state_version: int = 1,
    updated_at_tick: int = 1,
) -> RobotState:
    resolved_task = TaskId(task_id) if task_id is not None else None
    return RobotState(
        robot_id=RobotId(robot_id),
        position=GridCoord(x=x, y=y),
        battery_level=85.0,
        battery_capacity=100.0,
        health=RobotHealthStatus.HEALTHY,
        availability=availability,
        current_task_id=resolved_task,
        current_path=Path(),
        state_version=state_version,
        updated_at_tick=updated_at_tick,
    )


def _make_local_perception(
    robot_state: RobotState,
    *,
    sim_tick: int = 3,
) -> LocalPerception:
    self_cell = PerceivedCell(
        coord=robot_state.position,
        kind=CellKind.TRAVERSABLE,
        is_traversable=True,
        occupancy=CellOccupancyStatus.SELF,
        occupant_robot_id=robot_state.robot_id,
    )
    return LocalPerception(
        observer_id=robot_state.robot_id,
        observer_position=robot_state.position,
        sim_tick=sim_tick,
        map_id=MapId("local-map"),
        map_width=6,
        map_height=5,
        perception_radius=0,
        perceived_cells=(self_cell,),
        nearby_obstacles=(),
        nearby_robots=(),
    )


def _make_open_map(width: int = 6, height: int = 5) -> WarehouseMap:
    cells = tuple(
        Cell(coord=GridCoord(x=x, y=y), kind=CellKind.TRAVERSABLE)
        for y in range(height)
        for x in range(width)
    )
    return WarehouseMap(map_id=MapId("engine-3-6-map"), width=width, height=height, cells=cells)


@pytest.mark.parametrize(
    "direction",
    [
        MovementDirection.NORTH,
        MovementDirection.EAST,
        MovementDirection.SOUTH,
        MovementDirection.WEST,
    ],
)
def test_direct_policy_translates_active_cardinal_intent_deterministically(
    direction: MovementDirection,
) -> None:
    policy = LocalIntentProposalPolicy()
    assert isinstance(policy, AgentDecisionPolicy)

    state = _make_robot_state("robot-dir", x=2, y=2, availability=RobotAvailability.NAVIGATING)
    perception = _make_local_perception(state, sim_tick=4)
    snapshot = LocalStateSnapshot(
        robot_id=state.robot_id,
        sim_tick=4,
        local_state=state,
        peer_states=(),
    )
    goal = state.position.step(direction)
    intent = LocalIntent(
        robot_id=state.robot_id,
        goal=goal,
        next_action=direction,
        planned_route=Path(waypoints=(state.position, goal), total_cost=1.0),
        priority=2,
        status=IntentStatus.ACTIVE,
        created_at_tick=1,
        updated_at_tick=4,
        intent_version=1,
    )

    state_before = state.model_dump()
    intent_before = intent.model_dump()
    perception_before = perception.model_dump()
    snapshot_before = snapshot.model_dump()

    out_a = policy.select_decision(
        local_state=state,
        perception=perception,
        local_intent=intent,
        local_state_snapshot=snapshot,
        sim_tick=4,
        inbox=(),
    )
    out_b = policy.select_decision(
        local_state=state,
        perception=perception,
        local_intent=intent,
        local_state_snapshot=snapshot,
        sim_tick=4,
        inbox=(),
    )

    assert isinstance(out_a, AgentDecisionOutput)
    assert out_a == out_b
    assert out_a.proposed_action.robot_id == RobotId("robot-dir")
    assert out_a.proposed_action.sim_tick == 4
    assert out_a.proposed_action.direction is direction
    assert out_a.proposed_action.target_cell is None
    assert out_a.outbound_messages == ()

    assert state.model_dump() == state_before
    assert intent.model_dump() == intent_before
    assert perception.model_dump() == perception_before
    assert snapshot.model_dump() == snapshot_before


def test_direct_policy_active_wait_and_fallback_wait_rules() -> None:
    policy = LocalIntentProposalPolicy()
    navigating = _make_robot_state("robot-w", x=3, y=1, availability=RobotAvailability.NAVIGATING)
    perception = _make_local_perception(navigating, sim_tick=5)
    local_snapshot = LocalStateSnapshot(
        robot_id=navigating.robot_id,
        sim_tick=5,
        local_state=navigating,
        peer_states=(),
    )

    # Active intent with MovementDirection.WAIT proposes WAIT at current position.
    wait_intent = LocalIntent(
        robot_id=navigating.robot_id,
        goal=navigating.position,
        next_action=MovementDirection.WAIT,
        status=IntentStatus.ACTIVE,
    )
    out_wait = policy.select_decision(
        local_state=navigating,
        perception=perception,
        local_intent=wait_intent,
        local_state_snapshot=local_snapshot,
        sim_tick=5,
        inbox=(),
    )
    assert out_wait.proposed_action.direction is MovementDirection.WAIT
    assert out_wait.proposed_action.target_cell == navigating.position
    assert out_wait.outbound_messages == ()

    # Missing intent or active intent with next_action=None proposes WAIT.
    out_none = policy.select_decision(
        local_state=navigating,
        perception=perception,
        local_intent=None,
        local_state_snapshot=local_snapshot,
        sim_tick=5,
        inbox=(),
    )
    assert out_none.proposed_action.direction is MovementDirection.WAIT
    assert out_none.proposed_action.target_cell == navigating.position

    no_action_intent = LocalIntent(
        robot_id=navigating.robot_id,
        goal=GridCoord(x=4, y=1),
        next_action=None,
        status=IntentStatus.ACTIVE,
    )
    out_no_action = policy.select_decision(
        local_state=navigating,
        perception=perception,
        local_intent=no_action_intent,
        local_state_snapshot=local_snapshot,
        sim_tick=5,
        inbox=(),
    )
    assert out_no_action.proposed_action.direction is MovementDirection.WAIT
    assert out_no_action.proposed_action.target_cell == navigating.position

    # Non-ACTIVE intent statuses fall back to WAIT even when next_action is EAST.
    for status in (
        IntentStatus.PROPOSED,
        IntentStatus.BLOCKED,
        IntentStatus.COMPLETED,
        IntentStatus.CANCELLED,
    ):
        inactive_intent = LocalIntent(
            robot_id=navigating.robot_id,
            goal=GridCoord(x=4, y=1),
            next_action=MovementDirection.EAST,
            status=status,
        )
        out_status = policy.select_decision(
            local_state=navigating,
            perception=perception,
            local_intent=inactive_intent,
            local_state_snapshot=local_snapshot,
            sim_tick=5,
            inbox=(),
        )
        assert out_status.proposed_action.direction is MovementDirection.WAIT
        assert out_status.proposed_action.target_cell == navigating.position


@pytest.mark.parametrize(
    "availability",
    [avail for avail in RobotAvailability if avail is not RobotAvailability.NAVIGATING],
)
def test_direct_policy_waits_when_robot_not_navigating(
    availability: RobotAvailability,
) -> None:
    policy = LocalIntentProposalPolicy()
    state = _make_robot_state("robot-avail", x=2, y=2, availability=availability)
    perception = _make_local_perception(state, sim_tick=2)
    local_snapshot = LocalStateSnapshot(
        robot_id=state.robot_id,
        sim_tick=2,
        local_state=state,
        peer_states=(),
    )
    active_east = LocalIntent(
        robot_id=state.robot_id,
        goal=GridCoord(x=3, y=2),
        next_action=MovementDirection.EAST,
        status=IntentStatus.ACTIVE,
    )

    out = policy.select_decision(
        local_state=state,
        perception=perception,
        local_intent=active_east,
        local_state_snapshot=local_snapshot,
        sim_tick=2,
        inbox=(),
    )
    assert out.proposed_action.direction is MovementDirection.WAIT
    assert out.proposed_action.target_cell == state.position
    assert out.outbound_messages == ()


def test_direct_policy_rejects_mismatched_intent_owner() -> None:
    policy = LocalIntentProposalPolicy()
    state = _make_robot_state("robot-a", x=2, y=2, availability=RobotAvailability.NAVIGATING)
    perception = _make_local_perception(state, sim_tick=2)
    local_snapshot = LocalStateSnapshot(
        robot_id=state.robot_id,
        sim_tick=2,
        local_state=state,
        peer_states=(),
    )
    foreign_intent = LocalIntent(
        robot_id=RobotId("robot-b"),
        goal=GridCoord(x=3, y=2),
        next_action=MovementDirection.EAST,
        status=IntentStatus.ACTIVE,
    )

    with pytest.raises(AgentDecisionError, match="does not belong"):
        policy.select_decision(
            local_state=state,
            perception=perception,
            local_intent=foreign_intent,
            local_state_snapshot=local_snapshot,
            sim_tick=2,
            inbox=(),
        )


def test_robot_agent_with_local_intent_proposal_policy_decide_integration() -> None:
    state = _make_robot_state("robot-1", x=1, y=1, availability=RobotAvailability.NAVIGATING)
    peer = _make_robot_state("robot-2", x=2, y=1, availability=RobotAvailability.IDLE)
    agent = RobotAgent(
        state,
        policy=LocalIntentProposalPolicy(),
        perception_config=PerceptionConfig(radius=2),
    )

    intent = LocalIntent(
        robot_id=RobotId("robot-1"),
        goal=GridCoord(x=1, y=3),
        next_action=MovementDirection.SOUTH,
        status=IntentStatus.ACTIVE,
        created_at_tick=1,
        updated_at_tick=2,
        intent_version=1,
    )
    agent.set_local_intent(intent)

    world_map = _make_open_map()
    world_snap = WorldSnapshot(
        sim_tick=2,
        state=RuntimeWorldSnapshot(
            sim_tick=2,
            warehouse_map=world_map,
            robots=(state, peer),
        ).to_json_state(),
    )

    state_before = agent.local_state.model_dump()
    intent_before = agent.local_intent.model_dump() if agent.local_intent is not None else None

    out1 = agent.decide(world_snap, ())
    out2 = agent.decide(world_snap, ())

    assert out1 == out2
    assert out1.proposed_action.robot_id == RobotId("robot-1")
    assert out1.proposed_action.sim_tick == 2
    assert out1.proposed_action.direction is MovementDirection.SOUTH
    assert out1.proposed_action.target_cell is None
    assert out1.outbound_messages == ()

    # Local state & intent remain unmutated; peer cache stays valid & records nearby peer.
    assert agent.local_state.model_dump() == state_before
    assert agent.local_intent is not None
    assert agent.local_intent.model_dump() == intent_before
    assert len(agent.peer_states) == 1
    assert agent.peer_states[0].state.robot_id == RobotId("robot-2")
    assert agent.local_state_snapshot.sim_tick == 2


def test_policy_module_has_no_central_planner_or_engine_dependencies() -> None:
    tree = ast.parse(inspect.getsource(policies_module))
    forbidden_modules = {
        "time",
        "datetime",
        "random",
        "edgefleet.simulation.world",
        "edgefleet.simulation.runner",
        "edgefleet.simulation.tasks",
    }
    imported_names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name not in forbidden_modules
                imported_names.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            assert node.module not in forbidden_modules
            for alias in node.names:
                imported_names.add(alias.name)

    assert "SimulationEngine" not in imported_names
    assert "RuntimeWorldState" not in imported_names
    assert "WorldSnapshot" not in imported_names


def test_simulation_engine_compatibility_with_local_intent_proposal_policy() -> None:
    class _AcceptAllValidator:
        def validate_proposals(
            self,
            tick: int,
            snapshot: WorldSnapshot,
            proposals: tuple[ProposedAction, ...],
        ) -> ProposalValidationReport:
            _ = (tick, snapshot)
            return ProposalValidationReport(accepted_actions=proposals)

    world_map = _make_open_map()
    r1_state = _make_robot_state(
        "robot-1",
        x=1,
        y=1,
        availability=RobotAvailability.NAVIGATING,
        state_version=1,
        updated_at_tick=0,
    )
    r2_state = _make_robot_state(
        "robot-2",
        x=4,
        y=2,
        availability=RobotAvailability.IDLE,
        state_version=0,
        updated_at_tick=0,
    )
    r3_state = _make_robot_state(
        "robot-3",
        x=3,
        y=3,
        availability=RobotAvailability.NAVIGATING,
        state_version=1,
        updated_at_tick=0,
    )
    world = RuntimeWorldState(
        RuntimeWorldSnapshot(
            sim_tick=0,
            warehouse_map=world_map,
            robots=(r1_state, r2_state, r3_state),
        )
    )

    a1 = RobotAgent(
        r1_state,
        policy=LocalIntentProposalPolicy(),
        initial_intent=LocalIntent(
            robot_id=RobotId("robot-1"),
            goal=GridCoord(x=2, y=1),
            next_action=MovementDirection.EAST,
            status=IntentStatus.ACTIVE,
        ),
    )
    a2 = RobotAgent(r2_state, policy=DefaultWaitPolicy())
    a3 = RobotAgent(
        r3_state,
        policy=LocalIntentProposalPolicy(),
        initial_intent=LocalIntent(
            robot_id=RobotId("robot-3"),
            goal=GridCoord(x=3, y=2),
            next_action=MovementDirection.NORTH,
            status=IntentStatus.PROPOSED,
        ),
    )

    engine = SimulationEngine(
        world_provider=world,
        proposal_validator=_AcceptAllValidator(),
        state_applicator=world,
        agents=(a1, a2, a3),
    )

    step = engine.step()
    assert step.executed_tick == 0
    assert step.resulting_tick == 1
    assert step.stage_trace == (
        SimulationStage.EVENT_INJECTION,
        SimulationStage.MESSAGE_DELIVERY,
        SimulationStage.AGENT_DECISIONS,
        SimulationStage.PROPOSAL_VALIDATION,
        SimulationStage.ATOMIC_APPLICATION,
        SimulationStage.EVENT_EMISSION,
    )

    proposals_by_robot = {a.robot_id: a for a in step.validation_report.accepted_actions}
    assert proposals_by_robot[RobotId("robot-1")].direction is MovementDirection.EAST
    assert proposals_by_robot[RobotId("robot-2")].direction is MovementDirection.WAIT
    assert proposals_by_robot[RobotId("robot-3")].direction is MovementDirection.WAIT

    # Stage 5 applied proposals to authoritative world without Stage 3 mutating agents.
    assert world.get_robot(RobotId("robot-1")).position == GridCoord(x=2, y=1)
    assert world.get_robot(RobotId("robot-2")).position == GridCoord(x=4, y=2)
    assert world.get_robot(RobotId("robot-3")).position == GridCoord(x=3, y=3)
    assert a1.local_state.position == GridCoord(x=1, y=1)
