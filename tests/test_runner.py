"""Unit and integration tests for the Phase 2 deterministic bootstrap runner."""

from __future__ import annotations

import ast
import inspect
import json
import random
from pathlib import Path
from unittest.mock import patch

import pytest
from pydantic import ValidationError

import edgefleet.cli as cli_module
import edgefleet.runner as runner_module
from edgefleet.domain.geometry import GridCoord, MovementDirection
from edgefleet.domain.identifiers import FrozenJsonMap, RobotId, ScenarioId
from edgefleet.domain.task import TaskStatus
from edgefleet.maps import load_map_from_file
from edgefleet.runner import (
    BootstrapEmptyMessageDeliverer,
    BootstrapEmptyProposalValidator,
    BootstrapRunConfig,
    RunnerExecutionError,
    run_bootstrap_simulation,
    validate_map_file,
)
from edgefleet.scenarios import ScenarioConfig, generate_scenario
from edgefleet.simulation import (
    ProposedAction,
    SimulationEngine,
    SimulationStage,
    SimulationStepError,
    WorldSnapshot,
)

EXAMPLE_MAP = Path("examples/maps/warehouse_5x4.json")


def test_bootstrap_runner_executes_ticks_and_preserves_initial_states() -> None:
    cfg = BootstrapRunConfig(
        map_path=EXAMPLE_MAP,
        scenario_id=ScenarioId("demo-warehouse"),
        seed=42,
        robot_count=3,
        task_count=4,
        ticks=5,
    )
    result = run_bootstrap_simulation(cfg)

    assert result.execution_mode == "bootstrap_phase2"
    assert result.autonomous_agents_active is False
    assert result.collision_validation_status == "not_implemented_bootstrap_only"
    assert result.task_allocation_status == "not_implemented_bootstrap_only"
    assert result.scenario_id == ScenarioId("demo-warehouse")
    assert result.seed == 42
    assert result.map_width == 5
    assert result.map_height == 4
    assert result.initial_tick == 0
    assert result.requested_ticks == 5
    assert result.completed_steps == 5
    assert result.final_tick == 5
    assert result.robot_count == 3
    assert result.task_count == 4
    assert result.emitted_event_count == 0
    assert result.status == "completed"

    expected_scenario = generate_scenario(
        load_map_from_file(EXAMPLE_MAP),
        ScenarioConfig(
            scenario_id=ScenarioId("demo-warehouse"),
            seed=42,
            robot_count=3,
            task_count=4,
        ),
    )
    assert [r.robot_id for r in result.robots] == [r.robot_id for r in expected_scenario.robots]
    assert [r.position for r in result.robots] == [
        r.initial_position for r in expected_scenario.robots
    ]
    assert all(t.status is TaskStatus.CREATED and t.assigned_robot_id is None for t in result.tasks)


def test_bootstrap_runner_supports_zero_tick_initialization_run() -> None:
    cfg = BootstrapRunConfig(
        map_path=EXAMPLE_MAP,
        scenario_id=ScenarioId("zero-tick"),
        seed=0,
        robot_count=2,
        task_count=1,
        ticks=0,
    )
    result = run_bootstrap_simulation(cfg)
    assert result.initial_tick == 0
    assert result.requested_ticks == 0
    assert result.completed_steps == 0
    assert result.final_tick == 0
    assert result.robot_count == 2
    assert result.task_count == 1


def test_bootstrap_runner_determinism_and_global_random_isolation() -> None:
    cfg = BootstrapRunConfig(
        map_path=EXAMPLE_MAP,
        scenario_id=ScenarioId("det-run"),
        seed=17,
        robot_count=3,
        task_count=3,
        ticks=4,
    )
    random.seed(999)
    expected_next_rand = random.Random(999).random()

    res1 = run_bootstrap_simulation(cfg)
    assert random.random() == expected_next_rand

    res2 = run_bootstrap_simulation(cfg)
    assert res1 == res2
    assert res1.to_canonical_json() == res2.to_canonical_json()
    parsed = json.loads(res1.to_canonical_json())
    assert parsed["seed"] == 17
    assert parsed["completed_steps"] == 4


def test_bootstrap_validator_and_deliverer_boundaries() -> None:
    validator = BootstrapEmptyProposalValidator()
    snap = WorldSnapshot(sim_tick=0, state=FrozenJsonMap())
    empty_report = validator.validate_proposals(0, snap, ())
    assert empty_report.accepted_actions == ()
    assert empty_report.rejected_actions == ()

    proposed = (
        ProposedAction(
            robot_id=RobotId("robot-01"),
            sim_tick=0,
            direction=MovementDirection.EAST,
            target_cell=GridCoord(x=1, y=0),
        ),
    )
    non_empty_report = validator.validate_proposals(0, snap, proposed)
    assert non_empty_report.accepted_actions == ()
    assert len(non_empty_report.rejected_actions) == 1
    assert "not implemented" in non_empty_report.rejected_actions[0].reason

    deliverer = BootstrapEmptyMessageDeliverer()
    assert deliverer.deliver_messages(0, (RobotId("robot-01"),)) == ()


def test_runner_map_validation_and_error_handling(tmp_path: Path) -> None:
    summary = validate_map_file(EXAMPLE_MAP)
    assert summary.status == "valid"
    assert summary.width == 5
    assert summary.height == 4
    assert summary.cell_count == 20
    assert summary.static_obstacle_count == 2
    assert summary.pickup_station_count == 2
    assert summary.drop_off_station_count == 2

    missing = tmp_path / "does_not_exist.json"
    with pytest.raises(RunnerExecutionError, match="not found"):
        validate_map_file(missing)
    with pytest.raises(RunnerExecutionError, match="not found"):
        run_bootstrap_simulation(
            BootstrapRunConfig(
                map_path=missing,
                scenario_id=ScenarioId("missing-map"),
                seed=1,
                robot_count=1,
                task_count=1,
                ticks=1,
            )
        )

    # Insufficient robot capacity raises RunnerExecutionError cleanly.
    with pytest.raises(RunnerExecutionError, match="eligible spawn"):
        run_bootstrap_simulation(
            BootstrapRunConfig(
                map_path=EXAMPLE_MAP,
                scenario_id=ScenarioId("too-many-robots"),
                seed=1,
                robot_count=99,
                task_count=1,
                ticks=1,
            )
        )

    # Negative/boolean seed or tick values fail strict config validation.
    with pytest.raises(ValidationError):
        BootstrapRunConfig(
            map_path=EXAMPLE_MAP,
            scenario_id=ScenarioId("bad-seed"),
            seed=-1,
            robot_count=1,
            task_count=1,
            ticks=1,
        )
    with pytest.raises(ValidationError):
        BootstrapRunConfig(
            map_path=EXAMPLE_MAP,
            scenario_id=ScenarioId("bool-ticks"),
            seed=1,
            robot_count=1,
            task_count=1,
            ticks=True,
        )


def test_runner_preserves_map_file_fails_on_step_error_and_avoids_nondeterministic_imports() -> (
    None
):
    before_bytes = EXAMPLE_MAP.read_bytes()
    cfg = BootstrapRunConfig(
        map_path=EXAMPLE_MAP,
        scenario_id=ScenarioId("immutable-file"),
        seed=12,
        robot_count=2,
        task_count=2,
        ticks=3,
    )
    res = run_bootstrap_simulation(cfg)
    assert res.completed_steps == 3
    assert EXAMPLE_MAP.read_bytes() == before_bytes

    # Failed engine step must propagate cleanly as RunnerExecutionError.
    with (
        patch.object(
            SimulationEngine,
            "step",
            side_effect=SimulationStepError(
                tick=0,
                stage=SimulationStage.ATOMIC_APPLICATION,
                message="injected step failure",
            ),
        ),
        pytest.raises(RunnerExecutionError, match="Simulation failed during step 0"),
    ):
        run_bootstrap_simulation(cfg)

    # Confirm no wall-clock, random, or UUID imports in runner/CLI modules.
    forbidden = {"time", "datetime", "random", "uuid"}
    for mod in (runner_module, cli_module):
        tree = ast.parse(inspect.getsource(mod))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name.split(".")[0] not in forbidden
            elif isinstance(node, ast.ImportFrom) and node.module is not None:
                assert node.module.split(".")[0] not in forbidden
