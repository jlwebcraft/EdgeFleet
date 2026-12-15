"""Unit tests for LocalIntent construction, validation, and JSON serialization (Roadmap 3.3)."""

from __future__ import annotations

import ast
import inspect
import json
from typing import Any, cast

import pytest
from pydantic import ValidationError

from edgefleet.agents import intent as intent_module
from edgefleet.agents.intent import IntentStatus, LocalIntent
from edgefleet.domain.geometry import GridCoord, MovementDirection
from edgefleet.domain.identifiers import RobotId
from edgefleet.domain.navigation import Path


def test_local_intent_construction_defaults_and_statuses() -> None:
    goal = GridCoord(x=4, y=2)

    minimal = LocalIntent(robot_id=RobotId("robot-1"), goal=goal)
    assert minimal.robot_id == RobotId("robot-1")
    assert minimal.goal == goal
    assert minimal.next_action is None
    assert minimal.planned_route == Path()
    assert minimal.planned_route.is_empty is True
    assert minimal.priority == 0
    assert minimal.status is IntentStatus.PROPOSED
    assert minimal.created_at_tick == 0
    assert minimal.updated_at_tick == 0
    assert minimal.intent_version == 0

    route = Path(
        waypoints=(
            GridCoord(x=1, y=2),
            GridCoord(x=2, y=2),
            GridCoord(x=3, y=2),
            GridCoord(x=4, y=2),
        ),
        total_cost=3.0,
    )
    for status in IntentStatus:
        intent = LocalIntent(
            robot_id=RobotId("robot-2"),
            goal=goal,
            next_action=MovementDirection.EAST,
            planned_route=route,
            priority=5,
            status=status,
            created_at_tick=2,
            updated_at_tick=4,
            intent_version=1,
        )
        assert intent.status is status
        assert intent.priority == 5
        assert intent.created_at_tick == 2
        assert intent.updated_at_tick == 4
        assert intent.intent_version == 1

    # Stationary WAIT action and empty planned route are supported cleanly.
    wait_intent = LocalIntent(
        robot_id=RobotId("robot-wait"),
        goal=GridCoord(x=1, y=1),
        next_action=MovementDirection.WAIT,
        planned_route=Path(),
        status=IntentStatus.BLOCKED,
        created_at_tick=3,
        updated_at_tick=3,
    )
    assert wait_intent.next_action is MovementDirection.WAIT
    assert wait_intent.planned_route.is_empty is True

    # Two-step route starting with a stationary wait step matches WAIT next_action.
    wait_step_route = Path(
        waypoints=(GridCoord(x=1, y=1), GridCoord(x=1, y=1), GridCoord(x=2, y=1)),
        total_cost=2.0,
    )
    wait_step_intent = LocalIntent(
        robot_id=RobotId("robot-wait-step"),
        goal=GridCoord(x=2, y=1),
        next_action=MovementDirection.WAIT,
        planned_route=wait_step_route,
    )
    assert wait_step_intent.next_action is MovementDirection.WAIT

    # Immutability: frozen model rejects in-place mutation.
    with pytest.raises(ValidationError):
        cast(Any, minimal).priority = 9


def test_local_intent_validation_rejects_invalid_fields_and_invariants() -> None:
    valid_goal = GridCoord(x=2, y=1)

    # 1. Invalid RobotId
    with pytest.raises(ValidationError):
        LocalIntent(robot_id=RobotId("  "), goal=valid_goal)

    # 2. Negative, boolean, and floating-point priority rejected
    with pytest.raises(ValidationError):
        LocalIntent(robot_id=RobotId("robot-1"), goal=valid_goal, priority=-1)
    with pytest.raises(ValidationError):
        LocalIntent(robot_id=RobotId("robot-1"), goal=valid_goal, priority=cast(Any, True))
    with pytest.raises(ValidationError):
        LocalIntent(robot_id=RobotId("robot-1"), goal=valid_goal, priority=cast(Any, 1.5))

    # 3. Negative intent_version and bool intent_version rejected
    with pytest.raises(ValidationError):
        LocalIntent(robot_id=RobotId("robot-1"), goal=valid_goal, intent_version=-1)
    with pytest.raises(ValidationError):
        LocalIntent(robot_id=RobotId("robot-1"), goal=valid_goal, intent_version=cast(Any, False))

    # 4. Invalid simulation ticks and updated_at_tick < created_at_tick
    with pytest.raises(ValidationError):
        LocalIntent(robot_id=RobotId("robot-1"), goal=valid_goal, created_at_tick=-1)
    with pytest.raises(ValidationError):
        LocalIntent(
            robot_id=RobotId("robot-1"),
            goal=valid_goal,
            created_at_tick=5,
            updated_at_tick=4,
        )

    # 5. Non-empty planned_route whose terminal goal differs from intent goal
    route_to_2_1 = Path(
        waypoints=(GridCoord(x=1, y=1), GridCoord(x=2, y=1)),
        total_cost=1.0,
    )
    with pytest.raises(ValidationError, match="must match intent goal"):
        LocalIntent(
            robot_id=RobotId("robot-1"),
            goal=GridCoord(x=3, y=1),
            planned_route=route_to_2_1,
        )

    # 6. Invalid 4-connected path (diagonal jump)
    with pytest.raises(ValidationError):
        LocalIntent(
            robot_id=RobotId("robot-1"),
            goal=GridCoord(x=1, y=1),
            planned_route=Path(
                waypoints=(GridCoord(x=0, y=0), GridCoord(x=1, y=1)), total_cost=1.0
            ),
        )

    # 7. Inconsistent next_action vs first step of planned_route
    with pytest.raises(ValidationError, match="contradicting planned_route next waypoint"):
        LocalIntent(
            robot_id=RobotId("robot-1"),
            goal=GridCoord(x=2, y=1),
            next_action=MovementDirection.NORTH,
            planned_route=route_to_2_1,
        )
    with pytest.raises(ValidationError, match="contradicting planned_route next waypoint"):
        LocalIntent(
            robot_id=RobotId("robot-1"),
            goal=GridCoord(x=2, y=1),
            next_action=MovementDirection.WAIT,
            planned_route=route_to_2_1,
        )

    # 8. Extra fields rejected
    with pytest.raises(ValidationError):
        LocalIntent.model_validate(
            {
                "robot_id": "robot-1",
                "goal": {"x": 1, "y": 1},
                "unexpected": True,
            }
        )


def test_local_intent_with_updates_and_canonical_json_determinism() -> None:
    route = Path(
        waypoints=(GridCoord(x=0, y=0), GridCoord(x=1, y=0), GridCoord(x=1, y=1)),
        total_cost=2.0,
    )
    intent_a = LocalIntent(
        robot_id=RobotId("robot-1"),
        goal=GridCoord(x=1, y=1),
        next_action=MovementDirection.EAST,
        planned_route=route,
        priority=2,
        status=IntentStatus.ACTIVE,
        created_at_tick=1,
        updated_at_tick=3,
        intent_version=1,
    )
    intent_b = LocalIntent(
        robot_id=RobotId("robot-1"),
        goal=GridCoord(x=1, y=1),
        next_action=MovementDirection.EAST,
        planned_route=route,
        priority=2,
        status=IntentStatus.ACTIVE,
        created_at_tick=1,
        updated_at_tick=3,
        intent_version=1,
    )

    assert intent_a.model_dump() == intent_b.model_dump()
    assert intent_a.to_canonical_json() == intent_b.to_canonical_json()
    assert intent_a.to_canonical_json(indent=None) == intent_b.to_canonical_json(indent=None)

    parsed = json.loads(intent_a.to_canonical_json(indent=None))
    expected_keys = sorted(
        [
            "created_at_tick",
            "goal",
            "intent_version",
            "next_action",
            "planned_route",
            "priority",
            "robot_id",
            "status",
            "updated_at_tick",
        ]
    )
    assert list(parsed.keys()) == expected_keys
    assert parsed["status"] == "active"
    assert parsed["next_action"] == "east"
    assert parsed["planned_route"]["waypoints"] == [
        {"x": 0, "y": 0},
        {"x": 1, "y": 0},
        {"x": 1, "y": 1},
    ]

    # Immutable replacement preserves prior instance and validates updates.
    updated = intent_a.with_updates(
        status=IntentStatus.COMPLETED,
        updated_at_tick=5,
        intent_version=2,
    )
    assert intent_a.status is IntentStatus.ACTIVE
    assert intent_a.intent_version == 1
    assert updated.status is IntentStatus.COMPLETED
    assert updated.updated_at_tick == 5
    assert updated.intent_version == 2
    assert updated is not intent_a

    # Invalid replacement raises ValidationError without mutating original.
    with pytest.raises(ValidationError):
        intent_a.with_updates(priority=-5)

    # Zero wall-clock or global-random dependencies inside intent module.
    forbidden = {"time", "datetime", "random", "uuid"}
    tree = ast.parse(inspect.getsource(intent_module))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name.split(".")[0] not in forbidden
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            assert node.module.split(".")[0] not in forbidden
