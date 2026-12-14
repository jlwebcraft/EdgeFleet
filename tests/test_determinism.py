"""Cross-process determinism tests across PYTHONHASHSEED values (Roadmap 2.9)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
EXAMPLE_MAP = "examples/maps/warehouse_5x4.json"

_INLINE_WORKFLOW = """
import json
from pathlib import Path
from edgefleet.domain import (
    EventCategory,
    GridCoord,
    MovementDirection,
    RobotAvailability,
    RobotId,
    ScenarioId,
    TaskId,
    TaskStatus,
)
from edgefleet.maps import load_map_from_file
from edgefleet.runner import BootstrapRunConfig, run_bootstrap_simulation
from edgefleet.scenarios import ScenarioConfig, generate_scenario
from edgefleet.simulation import (
    AgentDecisionOutput,
    ProposalValidationReport,
    ProposedAction,
    RobotStateUpdate,
    RuntimeWorldState,
    ScheduledEvent,
    SimulationEngine,
)

m = load_map_from_file(Path("examples/maps/warehouse_5x4.json"))
cfg = ScenarioConfig(
    scenario_id=ScenarioId("cross-proc-det"),
    seed=42,
    robot_count=3,
    task_count=4,
    allow_station_spawns=False,
)
scen = generate_scenario(m, cfg)
world = RuntimeWorldState.from_scenario(scen, initial_tick=0)
t1, t2 = TaskId("task-01"), TaskId("task-02")
r1, r2 = RobotId("robot-01"), RobotId("robot-02")

world.assign_task(t1, robot_id=r1, at_tick=0)
world.transition_task(t1, target_status=TaskStatus.ACCEPTED, at_tick=0)
world.transition_task(t1, target_status=TaskStatus.IN_PROGRESS, at_tick=0)
world.transition_task(t1, target_status=TaskStatus.COMPLETED, at_tick=0)
world.assign_task(t2, robot_id=r2, at_tick=0)
world.apply_state_updates(
    (RobotStateUpdate(robot_id=r1, battery_level=88.5),),
    updated_at_tick=0,
)

class _WaitAgent:
    def __init__(self, robot_id: RobotId) -> None:
        self._robot_id = robot_id
    @property
    def robot_id(self) -> RobotId:
        return self._robot_id
    def decide(self, snapshot, inbox):
        _ = inbox
        return AgentDecisionOutput(
            proposed_action=ProposedAction(
                robot_id=self._robot_id,
                sim_tick=snapshot.sim_tick,
                direction=MovementDirection.WAIT,
            )
        )

class _WaitValidator:
    def validate_proposals(self, tick, snapshot, proposals):
        _ = (tick, snapshot)
        return ProposalValidationReport(accepted_actions=proposals)

engine = SimulationEngine(
    world_provider=world,
    proposal_validator=_WaitValidator(),
    state_applicator=world,
    agents=(_WaitAgent(r2), _WaitAgent(r1)),
)
engine.step()
engine.step()

bootstrap = run_bootstrap_simulation(
    BootstrapRunConfig(
        map_path=Path("examples/maps/warehouse_5x4.json"),
        scenario_id=ScenarioId("cross-proc-boot"),
        seed=42,
        robot_count=3,
        task_count=4,
        ticks=5,
    )
)
payload = {
    "world": world.snapshot.to_json_state().to_dict(),
    "events": [e.model_dump(mode="json") for e in engine.event_history],
    "bootstrap": json.loads(bootstrap.to_canonical_json(indent=None)),
}
print(json.dumps(payload, sort_keys=True))
"""


def test_cross_process_determinism_across_hash_seeds() -> None:
    hash_seeds = ("1", "42", "999")
    outputs: list[str] = []
    for hash_seed in hash_seeds:
        env = dict(os.environ)
        env["PYTHONHASHSEED"] = hash_seed
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        proc = subprocess.run(
            [sys.executable, "-c", _INLINE_WORKFLOW],
            cwd=REPO_ROOT,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, f"PYTHONHASHSEED={hash_seed} failed: {proc.stderr}"
        outputs.append(proc.stdout.strip())

    assert len(set(outputs)) == 1
    parsed = json.loads(outputs[0])
    assert parsed["world"]["sim_tick"] == 2
    assert len(parsed["events"]) == 4
    assert parsed["bootstrap"]["completed_steps"] == 5
    # Verify no local workspace path leaked into serialized deterministic payload.
    assert str(REPO_ROOT) not in outputs[0]


def test_cli_cross_process_determinism_across_hash_seeds() -> None:
    hash_seeds = ("1", "42", "999")
    cli_outputs: list[str] = []
    for hash_seed in hash_seeds:
        env = dict(os.environ)
        env["PYTHONHASHSEED"] = hash_seed
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "edgefleet",
                "run",
                "--map",
                EXAMPLE_MAP,
                "--scenario-id",
                "hashseed-cli",
                "--seed",
                "42",
                "--robots",
                "3",
                "--tasks",
                "4",
                "--ticks",
                "6",
                "--compact",
            ],
            cwd=REPO_ROOT,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, f"CLI PYTHONHASHSEED={hash_seed} failed: {proc.stderr}"
        cli_outputs.append(proc.stdout)

    assert len(set(cli_outputs)) == 1
    parsed = json.loads(cli_outputs[0])
    assert parsed["completed_steps"] == 6
    assert parsed["final_tick"] == 6


def test_cli_render_cross_process_determinism(tmp_path: Path) -> None:
    hash_seeds = ("1", "42", "999")
    rendered_bytes: list[bytes] = []
    for hash_seed in hash_seeds:
        svg_file = tmp_path / f"render_{hash_seed}.svg"
        env = dict(os.environ)
        env["PYTHONHASHSEED"] = hash_seed
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "edgefleet",
                "render",
                "--map",
                EXAMPLE_MAP,
                "--output",
                str(svg_file),
                "--scenario-id",
                "hashseed-viz",
                "--seed",
                "42",
                "--robots",
                "3",
                "--tasks",
                "4",
                "--ticks",
                "2",
                "--compact",
            ],
            cwd=REPO_ROOT,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, f"Render PYTHONHASHSEED={hash_seed} failed: {proc.stderr}"
        rendered_bytes.append(svg_file.read_bytes())

    assert len(set(rendered_bytes)) == 1
    assert str(tmp_path).encode("utf-8") not in rendered_bytes[0]
