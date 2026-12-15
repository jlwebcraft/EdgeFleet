"""Multi-agent state ownership, cache isolation, and independent decision tests (Roadmap 3.7)."""

from __future__ import annotations

import pytest

from edgefleet.agents import (
    AgentConfigurationError,
    DefaultWaitPolicy,
    IntentStatus,
    LocalIntent,
    LocalIntentProposalPolicy,
    LocalPerception,
    LocalStateSnapshot,
    PeerStateSnapshot,
    PerceptionConfig,
    RobotAgent,
    StateFreshnessStatus,
    StateVersionError,
)
from edgefleet.domain.geometry import GridCoord, MovementDirection
from edgefleet.domain.identifiers import MapId, MessageId, RobotId, TaskId
from edgefleet.domain.messaging import MessageEnvelope, MessageType
from edgefleet.domain.navigation import Path
from edgefleet.domain.robot import RobotAvailability, RobotHealthStatus, RobotState
from edgefleet.domain.task import TaskDefinition
from edgefleet.domain.warehouse import Cell, CellKind, WarehouseMap
from edgefleet.simulation import (
    AgentDecisionOutput,
    DeliveredMessage,
    ProposedAction,
    RuntimeWorldSnapshot,
    WorldSnapshot,
)


def _make_robot_state(
    robot_id: str,
    *,
    x: int,
    y: int,
    battery_level: float = 90.0,
    availability: RobotAvailability = RobotAvailability.IDLE,
    task_id: str | None = None,
    state_version: int = 0,
    updated_at_tick: int = 0,
) -> RobotState:
    return RobotState(
        robot_id=RobotId(robot_id),
        position=GridCoord(x=x, y=y),
        battery_level=battery_level,
        battery_capacity=100.0,
        health=RobotHealthStatus.HEALTHY,
        availability=availability,
        current_task_id=TaskId(task_id) if task_id is not None else None,
        current_path=Path(),
        state_version=state_version,
        updated_at_tick=updated_at_tick,
    )


def _make_open_map(width: int = 6, height: int = 5) -> WarehouseMap:
    cells = tuple(
        Cell(coord=GridCoord(x=x, y=y), kind=CellKind.TRAVERSABLE)
        for y in range(height)
        for x in range(width)
    )
    return WarehouseMap(
        map_id=MapId("isolation-test-map"),
        width=width,
        height=height,
        cells=cells,
    )


def _make_world_snapshot(
    *,
    sim_tick: int,
    robots: tuple[RobotState, ...],
    tasks: tuple[TaskDefinition, ...] = (),
) -> WorldSnapshot:
    runtime = RuntimeWorldSnapshot(
        sim_tick=sim_tick,
        warehouse_map=_make_open_map(),
        robots=robots,
        task_definitions=tasks,
    )
    return WorldSnapshot(sim_tick=sim_tick, state=runtime.to_json_state())


def test_three_agents_own_independent_local_state() -> None:
    input_a = _make_robot_state(
        "robot-a",
        x=0,
        y=1,
        battery_level=95.0,
        availability=RobotAvailability.IDLE,
    )
    input_b = _make_robot_state(
        "robot-b",
        x=2,
        y=1,
        battery_level=80.0,
        availability=RobotAvailability.ASSIGNED,
        task_id="task-b",
        state_version=1,
        updated_at_tick=2,
    )
    input_c = _make_robot_state(
        "robot-c",
        x=4,
        y=3,
        battery_level=65.0,
        availability=RobotAvailability.NAVIGATING,
        task_id="task-c",
        state_version=2,
        updated_at_tick=3,
    )

    agent_a = RobotAgent(input_a)
    agent_b = RobotAgent(input_b)
    agent_c = RobotAgent(input_c)

    # Caller input objects are never aliased; all stored states are distinct objects.
    assert agent_a.local_state is not input_a
    assert agent_b.local_state is not input_b
    assert agent_c.local_state is not input_c
    assert agent_a.local_state is not agent_b.local_state
    assert agent_a.local_state is not agent_c.local_state
    assert agent_b.local_state is not agent_c.local_state

    assert agent_a.local_state == input_a
    assert agent_b.local_state == input_b
    assert agent_c.local_state == input_c

    assert agent_a.local_state.robot_id == RobotId("robot-a")
    assert agent_b.local_state.robot_id == RobotId("robot-b")
    assert agent_c.local_state.robot_id == RobotId("robot-c")

    assert agent_a.local_state.availability is RobotAvailability.IDLE
    assert agent_b.local_state.availability is RobotAvailability.ASSIGNED
    assert agent_c.local_state.availability is RobotAvailability.NAVIGATING

    # Each agent also maintains an isolated, correctly attributed LocalStateSnapshot.
    snap_a = agent_a.local_state_snapshot
    snap_b = agent_b.local_state_snapshot
    snap_c = agent_c.local_state_snapshot

    assert snap_a is not snap_b
    assert snap_a is not snap_c
    assert snap_b is not snap_c

    assert snap_a.robot_id == RobotId("robot-a")
    assert snap_b.robot_id == RobotId("robot-b")
    assert snap_c.robot_id == RobotId("robot-c")

    assert snap_a.local_state == agent_a.local_state
    assert snap_b.local_state == agent_b.local_state
    assert snap_c.local_state == agent_c.local_state


def test_state_updates_are_isolated_across_agents() -> None:
    state_a0 = _make_robot_state("robot-a", x=0, y=0, battery_level=90.0)
    state_b0 = _make_robot_state("robot-b", x=1, y=0, battery_level=85.0)
    state_c0 = _make_robot_state("robot-c", x=2, y=0, battery_level=70.0)

    agent_a = RobotAgent(state_a0)
    agent_b = RobotAgent(state_b0)
    agent_c = RobotAgent(state_c0)

    before_a = agent_a.local_state.model_dump()
    before_c = agent_c.local_state.model_dump()
    snap_a_before = agent_a.local_state_snapshot
    snap_c_before = agent_c.local_state_snapshot

    incoming_b1 = state_b0.with_updates(
        position=GridCoord(x=1, y=1),
        battery_level=82.5,
        availability=RobotAvailability.ASSIGNED,
        current_task_id=TaskId("task-b"),
        state_version=1,
        updated_at_tick=3,
    )
    incoming_b1_dump = incoming_b1.model_dump()

    status = agent_b.update_local_state(incoming_b1)
    assert status is StateFreshnessStatus.ACCEPTED

    assert agent_b.local_state == incoming_b1
    assert agent_b.local_state is not incoming_b1
    assert incoming_b1.model_dump() == incoming_b1_dump
    assert agent_b.local_state_snapshot.local_state == agent_b.local_state
    assert agent_b.local_state_snapshot.sim_tick == 3

    # Agents A and C retain exact previous state, version, tick, and snapshots.
    assert agent_a.local_state.model_dump() == before_a
    assert agent_c.local_state.model_dump() == before_c
    assert agent_a.local_state.state_version == 0
    assert agent_c.local_state.state_version == 0
    assert agent_a.local_state.updated_at_tick == 0
    assert agent_c.local_state.updated_at_tick == 0
    assert agent_a.local_state_snapshot == snap_a_before
    assert agent_c.local_state_snapshot == snap_c_before

    # Submitting a foreign robot state fails safely without cross-agent mutation.
    with pytest.raises(StateVersionError, match="foreign robot_id"):
        agent_a.update_local_state(incoming_b1)
    assert agent_a.local_state.model_dump() == before_a
    assert agent_b.local_state == incoming_b1
    assert agent_c.local_state.model_dump() == before_c


def test_intent_ownership_is_isolated_across_agents() -> None:
    def _current_intent(agent: RobotAgent) -> LocalIntent | None:
        return agent.local_intent

    agent_a = RobotAgent(_make_robot_state("robot-a", x=0, y=0))
    agent_b = RobotAgent(_make_robot_state("robot-b", x=1, y=0))
    agent_c = RobotAgent(_make_robot_state("robot-c", x=2, y=0))

    assert _current_intent(agent_a) is None
    assert _current_intent(agent_b) is None
    assert _current_intent(agent_c) is None

    input_intent_a = LocalIntent(
        robot_id=RobotId("robot-a"),
        goal=GridCoord(x=1, y=0),
        next_action=MovementDirection.EAST,
        status=IntentStatus.ACTIVE,
        created_at_tick=1,
        updated_at_tick=1,
        intent_version=0,
    )
    input_intent_b = LocalIntent(
        robot_id=RobotId("robot-b"),
        goal=GridCoord(x=1, y=2),
        next_action=MovementDirection.SOUTH,
        status=IntentStatus.ACTIVE,
        created_at_tick=1,
        updated_at_tick=1,
        intent_version=0,
    )
    input_intent_c = LocalIntent(
        robot_id=RobotId("robot-c"),
        goal=GridCoord(x=2, y=0),
        next_action=MovementDirection.WAIT,
        status=IntentStatus.PROPOSED,
        created_at_tick=1,
        updated_at_tick=1,
        intent_version=0,
    )

    stored_a0 = agent_a.set_local_intent(input_intent_a)
    stored_b0 = agent_b.set_local_intent(input_intent_b)
    stored_c0 = agent_c.set_local_intent(input_intent_c)

    assert stored_a0 == input_intent_a and stored_a0 is not input_intent_a
    assert stored_b0 == input_intent_b and stored_b0 is not input_intent_b
    assert stored_c0 == input_intent_c and stored_c0 is not input_intent_c
    assert _current_intent(agent_a) is stored_a0
    assert _current_intent(agent_b) is stored_b0
    assert _current_intent(agent_c) is stored_c0
    assert _current_intent(agent_a) is not _current_intent(agent_b)
    assert _current_intent(agent_b) is not _current_intent(agent_c)

    # Replacing Agent A's intent leaves A's previous immutable snapshot and B/C intact.
    replacement_a1 = stored_a0.with_updates(
        status=IntentStatus.BLOCKED,
        next_action=MovementDirection.WAIT,
        updated_at_tick=2,
        intent_version=1,
    )
    stored_a1 = agent_a.set_local_intent(replacement_a1)
    assert stored_a1.intent_version == 1
    assert stored_a0.status is IntentStatus.ACTIVE
    assert stored_a0.intent_version == 0
    assert _current_intent(agent_b) == input_intent_b
    assert _current_intent(agent_c) == input_intent_c

    # Clearing Agent B's intent does not clear Agent A or Agent C.
    agent_b.clear_local_intent()
    assert _current_intent(agent_b) is None
    assert _current_intent(agent_a) == replacement_a1
    assert _current_intent(agent_c) == input_intent_c

    # Assigning a foreign intent raises AgentConfigurationError cleanly.
    with pytest.raises(AgentConfigurationError, match="cannot accept LocalIntent owned by"):
        agent_c.set_local_intent(stored_a1)
    assert _current_intent(agent_c) == input_intent_c


def test_peer_state_caches_and_local_snapshots_are_isolated() -> None:
    s_a = _make_robot_state("robot-a", x=1, y=1, state_version=1, updated_at_tick=1)
    s_b = _make_robot_state("robot-b", x=2, y=1, state_version=2, updated_at_tick=2)
    s_c = _make_robot_state("robot-c", x=3, y=1, state_version=1, updated_at_tick=2)

    cfg = PerceptionConfig(radius=3)
    agent_a = RobotAgent(s_a, perception_config=cfg)
    agent_b = RobotAgent(s_b, perception_config=cfg)
    agent_c = RobotAgent(s_c, perception_config=cfg)

    world_snapshot = _make_world_snapshot(sim_tick=2, robots=(s_a, s_b, s_c))

    def _current_peers(agent: RobotAgent) -> tuple[PeerStateSnapshot, ...]:
        return agent.peer_states

    assert _current_peers(agent_a) == ()
    assert _current_peers(agent_b) == ()
    assert _current_peers(agent_c) == ()
    assert agent_a.local_state_snapshot.peer_states == ()
    assert agent_b.local_state_snapshot.peer_states == ()
    assert agent_c.local_state_snapshot.peer_states == ()

    # Observe strictly for Agent A.
    perc_a = agent_a.perceive(world_snapshot)
    statuses_a = agent_a.observe_perception(perc_a)
    assert statuses_a[RobotId("robot-b")] is StateFreshnessStatus.ACCEPTED
    assert statuses_a[RobotId("robot-c")] is StateFreshnessStatus.ACCEPTED

    snap_a = agent_a.local_state_snapshot
    peers_a = _current_peers(agent_a)
    assert snap_a.robot_id == RobotId("robot-a")
    assert snap_a.peer_ids == (RobotId("robot-b"), RobotId("robot-c"))
    assert [p.state.robot_id for p in peers_a] == [
        RobotId("robot-b"),
        RobotId("robot-c"),
    ]
    assert peers_a[0].state.position == GridCoord(x=2, y=1)
    assert peers_a[0].state.state_version == 2

    # Agents B and C caches and snapshots remain completely untouched.
    assert _current_peers(agent_b) == ()
    assert _current_peers(agent_c) == ()
    assert agent_b.local_state_snapshot.peer_states == ()
    assert agent_c.local_state_snapshot.peer_states == ()

    # Now observe strictly for Agent B; Agent A and Agent C stay untouched.
    perc_b = agent_b.perceive(world_snapshot)
    statuses_b = agent_b.observe_perception(perc_b)
    assert statuses_b[RobotId("robot-a")] is StateFreshnessStatus.ACCEPTED
    assert statuses_b[RobotId("robot-c")] is StateFreshnessStatus.ACCEPTED

    snap_b = agent_b.local_state_snapshot
    assert snap_b.robot_id == RobotId("robot-b")
    assert snap_b.peer_ids == (RobotId("robot-a"), RobotId("robot-c"))
    assert snap_a == agent_a.local_state_snapshot
    assert agent_a.local_state_snapshot is not agent_b.local_state_snapshot
    assert _current_peers(agent_c) == ()
    assert agent_c.local_state_snapshot.peer_states == ()


def test_three_independent_decision_cycles_and_order_invariance() -> None:
    s_a = _make_robot_state(
        "robot-a",
        x=1,
        y=2,
        availability=RobotAvailability.NAVIGATING,
        state_version=1,
        updated_at_tick=3,
    )
    s_b = _make_robot_state(
        "robot-b",
        x=2,
        y=2,
        availability=RobotAvailability.IDLE,
        state_version=0,
        updated_at_tick=3,
    )
    s_c = _make_robot_state(
        "robot-c",
        x=4,
        y=1,
        availability=RobotAvailability.NAVIGATING,
        state_version=2,
        updated_at_tick=3,
    )

    intent_a = LocalIntent(
        robot_id=RobotId("robot-a"),
        goal=GridCoord(x=2, y=2),
        next_action=MovementDirection.EAST,
        status=IntentStatus.ACTIVE,
        created_at_tick=3,
        updated_at_tick=3,
        intent_version=0,
    )
    intent_c = LocalIntent(
        robot_id=RobotId("robot-c"),
        goal=GridCoord(x=4, y=2),
        next_action=MovementDirection.SOUTH,
        status=IntentStatus.ACTIVE,
        created_at_tick=3,
        updated_at_tick=3,
        intent_version=0,
    )

    def _build_triplet() -> tuple[RobotAgent, RobotAgent, RobotAgent]:
        return (
            RobotAgent(s_a, policy=LocalIntentProposalPolicy(), initial_intent=intent_a),
            RobotAgent(s_b, policy=DefaultWaitPolicy()),
            RobotAgent(s_c, policy=LocalIntentProposalPolicy(), initial_intent=intent_c),
        )

    world_snapshot = _make_world_snapshot(sim_tick=4, robots=(s_a, s_b, s_c))

    # Order 1: A, B, C
    a1, b1, c1 = _build_triplet()
    state_dumps_1 = (
        a1.local_state.model_dump(),
        b1.local_state.model_dump(),
        c1.local_state.model_dump(),
    )
    intent_dumps_1 = (
        a1.local_intent.model_dump() if a1.local_intent else None,
        None,
        c1.local_intent.model_dump() if c1.local_intent else None,
    )
    out1_a = a1.decide(world_snapshot, ())
    out1_b = b1.decide(world_snapshot, ())
    out1_c = c1.decide(world_snapshot, ())

    assert out1_a.proposed_action.robot_id == RobotId("robot-a")
    assert out1_a.proposed_action.sim_tick == 4
    assert out1_a.proposed_action.direction is MovementDirection.EAST
    assert out1_a.outbound_messages == ()

    assert out1_b.proposed_action.robot_id == RobotId("robot-b")
    assert out1_b.proposed_action.sim_tick == 4
    assert out1_b.proposed_action.direction is MovementDirection.WAIT
    assert out1_b.proposed_action.target_cell == GridCoord(x=2, y=2)
    assert out1_b.outbound_messages == ()

    assert out1_c.proposed_action.robot_id == RobotId("robot-c")
    assert out1_c.proposed_action.sim_tick == 4
    assert out1_c.proposed_action.direction is MovementDirection.SOUTH
    assert out1_c.outbound_messages == ()

    assert (
        a1.local_state.model_dump(),
        b1.local_state.model_dump(),
        c1.local_state.model_dump(),
    ) == state_dumps_1
    assert (
        a1.local_intent.model_dump() if a1.local_intent else None,
        b1.local_intent,
        c1.local_intent.model_dump() if c1.local_intent else None,
    ) == intent_dumps_1
    assert a1.local_state_snapshot.robot_id == RobotId("robot-a")
    assert b1.local_state_snapshot.robot_id == RobotId("robot-b")
    assert c1.local_state_snapshot.robot_id == RobotId("robot-c")

    # Order 2: C, A, B — per-agent decisions stay field-identical.
    a2, b2, c2 = _build_triplet()
    out2_c = c2.decide(world_snapshot, ())
    out2_a = a2.decide(world_snapshot, ())
    out2_b = b2.decide(world_snapshot, ())

    assert out2_a == out1_a
    assert out2_b == out1_b
    assert out2_c == out1_c


def test_independent_agent_outbound_messages_stay_isolated() -> None:
    class _TaggedWaitPolicy:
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
            _ = (perception, local_intent, local_state_snapshot, inbox)
            return AgentDecisionOutput(
                proposed_action=ProposedAction(
                    robot_id=local_state.robot_id,
                    sim_tick=sim_tick,
                    direction=MovementDirection.WAIT,
                    target_cell=local_state.position,
                ),
                outbound_messages=(
                    MessageEnvelope(
                        message_id=MessageId(f"hb-{local_state.robot_id}-{sim_tick}"),
                        sender_id=local_state.robot_id,
                        sim_tick=sim_tick,
                        sequence_number=0,
                        expires_at_tick=sim_tick + 2,
                        message_type=MessageType.HEARTBEAT,
                        payload={"sender": local_state.robot_id.root},
                    ),
                ),
            )

    s_a = _make_robot_state("robot-a", x=0, y=0)
    s_b = _make_robot_state("robot-b", x=1, y=0)
    s_c = _make_robot_state("robot-c", x=2, y=0)
    snap = _make_world_snapshot(sim_tick=1, robots=(s_a, s_b, s_c))

    agent_a = RobotAgent(s_a, policy=_TaggedWaitPolicy())
    agent_b = RobotAgent(s_b, policy=DefaultWaitPolicy())
    agent_c = RobotAgent(s_c, policy=_TaggedWaitPolicy())

    out_a = agent_a.decide(snap, ())
    out_b = agent_b.decide(snap, ())
    out_c = agent_c.decide(snap, ())

    assert len(out_a.outbound_messages) == 1
    assert out_a.outbound_messages[0].sender_id == RobotId("robot-a")
    assert out_b.outbound_messages == ()
    assert len(out_c.outbound_messages) == 1
    assert out_c.outbound_messages[0].sender_id == RobotId("robot-c")
