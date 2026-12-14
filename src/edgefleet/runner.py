"""Deterministic bootstrap simulation runner composing Phase 2 components (Roadmap 2.8)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, ValidationError

from edgefleet.domain.geometry import GridCoord
from edgefleet.domain.identifiers import FiniteFloat, MapId, RobotId, ScenarioId, TaskId
from edgefleet.domain.robot import RobotAvailability, RobotHealthStatus
from edgefleet.domain.task import TaskStatus
from edgefleet.domain.timing import SimulationTick
from edgefleet.maps import MapLoadError, load_map_from_file
from edgefleet.scenarios import ScenarioConfig, ScenarioGenerationError, generate_scenario
from edgefleet.simulation import (
    DeliveredMessage,
    EngineConfigurationError,
    EngineStateError,
    EventScheduleQueue,
    ProposalValidationReport,
    ProposedAction,
    RejectedAction,
    RobotInitializationError,
    RuntimeWorldState,
    SimulationEngine,
    SimulationStepError,
    TaskInitializationError,
    WorldSnapshot,
    WorldStateError,
)


class RunnerError(Exception):
    """Base error raised for runner configuration, loading, or execution failures."""


class RunnerConfigurationError(RunnerError):
    """Raised when runner or scenario configuration arguments are invalid."""


class RunnerExecutionError(RunnerError):
    """Raised when map loading, world initialization, or simulation stepping fails."""


class BootstrapEmptyProposalValidator:
    """Strictly scoped Stage 4 validator for Phase 2 bootstrap runs.

    Accepts *only* an empty proposal collection and rejects every movement or
    action proposal. Never substitutes for Phase 6 collision checking.
    """

    def validate_proposals(
        self,
        tick: int,
        snapshot: WorldSnapshot,
        proposals: tuple[ProposedAction, ...],
    ) -> ProposalValidationReport:
        """Accept empty proposals; reject any non-empty movement/action proposal."""
        _ = (tick, snapshot)
        if not proposals:
            return ProposalValidationReport(accepted_actions=(), rejected_actions=())
        rejected = tuple(
            RejectedAction(
                action=action,
                reason=(
                    "Bootstrap mode forbids movement/action proposals: "
                    "Phase 3 RobotAgent and Phase 6 collision validation are not implemented."
                ),
            )
            for action in proposals
        )
        return ProposalValidationReport(accepted_actions=(), rejected_actions=rejected)


class BootstrapEmptyMessageDeliverer:
    """Explicit no-network Stage 2 deliverer for Phase 2 bootstrap execution."""

    def deliver_messages(
        self,
        tick: int,
        registered_robots: tuple[RobotId, ...],
    ) -> tuple[DeliveredMessage, ...]:
        """Return empty tuple because Phase 5 P2P transport is not implemented."""
        _ = (tick, registered_robots)
        return ()


class BootstrapRunConfig(BaseModel):
    """Validated input configuration for executing a Phase 2 bootstrap run."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    map_path: Path
    scenario_id: ScenarioId
    seed: StrictInt = Field(ge=0)
    robot_count: StrictInt = Field(ge=0)
    task_count: StrictInt = Field(ge=0)
    ticks: SimulationTick = 0
    allow_station_spawns: bool = True


class BootstrapRobotSummary(BaseModel):
    """Deterministic per-robot state summary included in ``BootstrapRunResult``."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    robot_id: RobotId
    position: GridCoord
    availability: RobotAvailability
    health: RobotHealthStatus
    battery_level: FiniteFloat
    current_task_id: TaskId | None = None


class BootstrapTaskSummary(BaseModel):
    """Deterministic per-task summary included in ``BootstrapRunResult``."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    task_id: TaskId
    status: TaskStatus
    assigned_robot_id: RobotId | None = None
    created_at_tick: SimulationTick


class BootstrapRunResult(BaseModel):
    """Deterministic, JSON-serializable summary of a completed bootstrap simulation run."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    execution_mode: Literal["bootstrap_phase2"] = "bootstrap_phase2"
    autonomous_agents_active: Literal[False] = False
    collision_validation_status: Literal["not_implemented_bootstrap_only"] = (
        "not_implemented_bootstrap_only"
    )
    task_allocation_status: Literal["not_implemented_bootstrap_only"] = (
        "not_implemented_bootstrap_only"
    )
    scenario_id: ScenarioId
    generator_version: StrictInt = Field(ge=1)
    seed: StrictInt = Field(ge=0)
    map_id: MapId
    map_width: StrictInt = Field(ge=1)
    map_height: StrictInt = Field(ge=1)
    robot_count: StrictInt = Field(ge=0)
    robots: tuple[BootstrapRobotSummary, ...]
    task_count: StrictInt = Field(ge=0)
    tasks: tuple[BootstrapTaskSummary, ...]
    initial_tick: SimulationTick
    requested_ticks: SimulationTick
    completed_steps: SimulationTick
    final_tick: SimulationTick
    emitted_event_count: StrictInt = Field(ge=0)
    status: Literal["completed"] = "completed"

    def to_canonical_json(self, *, indent: int | None = 2) -> str:
        """Serialize this run summary into deterministic, sorted-key JSON."""
        return json.dumps(self.model_dump(mode="json"), sort_keys=True, indent=indent)


class MapValidationSummary(BaseModel):
    """Deterministic summary produced after validating a warehouse map file."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    status: Literal["valid"] = "valid"
    map_id: MapId
    width: StrictInt = Field(ge=1)
    height: StrictInt = Field(ge=1)
    cell_count: StrictInt = Field(ge=1)
    traversable_count: StrictInt = Field(ge=0)
    static_obstacle_count: StrictInt = Field(ge=0)
    pickup_station_count: StrictInt = Field(ge=0)
    drop_off_station_count: StrictInt = Field(ge=0)

    def to_canonical_json(self, *, indent: int | None = 2) -> str:
        """Serialize this map summary into deterministic, sorted-key JSON."""
        return json.dumps(self.model_dump(mode="json"), sort_keys=True, indent=indent)


def validate_map_file(map_path: str | os.PathLike[str]) -> MapValidationSummary:
    """Load and validate a warehouse map file via ``edgefleet.maps.load_map_from_file``."""
    try:
        warehouse_map = load_map_from_file(map_path)
    except MapLoadError as exc:
        raise RunnerExecutionError(str(exc)) from exc

    traversable = sum(1 for cell in warehouse_map.cells if cell.is_traversable)
    return MapValidationSummary(
        map_id=warehouse_map.map_id,
        width=warehouse_map.width,
        height=warehouse_map.height,
        cell_count=len(warehouse_map.cells),
        traversable_count=traversable,
        static_obstacle_count=len(warehouse_map.static_obstacles),
        pickup_station_count=len(warehouse_map.pickup_stations),
        drop_off_station_count=len(warehouse_map.drop_off_stations),
    )


def run_bootstrap_simulation(config: BootstrapRunConfig) -> BootstrapRunResult:
    """Execute a deterministic Phase 2 bootstrap simulation run without fake autonomy.

    Composes ``load_map_from_file``, ``generate_scenario``, ``RuntimeWorldState``,
    ``EventScheduleQueue``, and ``SimulationEngine`` using explicitly scoped bootstrap
    collaborators (`BootstrapEmptyProposalValidator` and `BootstrapEmptyMessageDeliverer`).
    """
    try:
        validated_config = BootstrapRunConfig.model_validate(config.model_dump())
    except ValidationError as exc:
        msg = f"Invalid bootstrap runner configuration: {exc}"
        raise RunnerConfigurationError(msg) from exc

    try:
        warehouse_map = load_map_from_file(validated_config.map_path)
    except MapLoadError as exc:
        raise RunnerExecutionError(str(exc)) from exc

    try:
        scenario_cfg = ScenarioConfig(
            scenario_id=validated_config.scenario_id,
            seed=validated_config.seed,
            robot_count=validated_config.robot_count,
            task_count=validated_config.task_count,
            allow_station_spawns=validated_config.allow_station_spawns,
        )
    except ValidationError as exc:
        msg = f"Invalid scenario configuration: {exc}"
        raise RunnerConfigurationError(msg) from exc

    try:
        scenario = generate_scenario(warehouse_map, scenario_cfg)
        world = RuntimeWorldState.from_scenario(scenario, initial_tick=0)
        engine = SimulationEngine(
            world_provider=world,
            proposal_validator=BootstrapEmptyProposalValidator(),
            state_applicator=world,
            agents=(),
            message_deliverer=BootstrapEmptyMessageDeliverer(),
            event_schedule=EventScheduleQueue(),
        )
    except (
        ScenarioGenerationError,
        RobotInitializationError,
        TaskInitializationError,
        WorldStateError,
        EngineConfigurationError,
    ) as exc:
        raise RunnerExecutionError(str(exc)) from exc

    initial_tick = engine.current_tick
    completed_steps = 0
    try:
        for _ in range(validated_config.ticks):
            engine.step()
            completed_steps += 1
    except (SimulationStepError, EngineStateError, WorldStateError) as exc:
        raise RunnerExecutionError(
            f"Simulation failed during step {completed_steps}: {exc}"
        ) from exc

    final_snapshot = world.snapshot
    robot_summaries = tuple(
        BootstrapRobotSummary(
            robot_id=robot.robot_id,
            position=robot.position,
            availability=robot.availability,
            health=robot.health,
            battery_level=robot.battery_level,
            current_task_id=robot.current_task_id,
        )
        for robot in final_snapshot.iter_robots()
    )
    task_summaries = tuple(
        BootstrapTaskSummary(
            task_id=task.task_id,
            status=task.status,
            assigned_robot_id=task.assigned_robot_id,
            created_at_tick=task.created_at_tick,
        )
        for task in final_snapshot.iter_tasks()
    )

    return BootstrapRunResult(
        scenario_id=scenario.scenario_id,
        generator_version=scenario.generator_version,
        seed=scenario.seed,
        map_id=warehouse_map.map_id,
        map_width=warehouse_map.width,
        map_height=warehouse_map.height,
        robot_count=len(robot_summaries),
        robots=robot_summaries,
        task_count=len(task_summaries),
        tasks=task_summaries,
        initial_tick=initial_tick,
        requested_ticks=validated_config.ticks,
        completed_steps=completed_steps,
        final_tick=engine.current_tick,
        emitted_event_count=len(engine.event_history),
    )
