"""Reproducible warehouse scenario generation using configurable maps and seeds (Roadmap 2.4)."""

from __future__ import annotations

import random
from typing import Final

from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator

from edgefleet.domain.geometry import GridCoord
from edgefleet.domain.identifiers import FiniteFloat, RobotId, ScenarioId, TaskId
from edgefleet.domain.robot import RobotDefinition
from edgefleet.domain.task import TaskDefinition
from edgefleet.domain.timing import SimulationTick
from edgefleet.domain.warehouse import WarehouseMap

SCENARIO_GENERATOR_VERSION: Final[int] = 1


class ScenarioGenerationError(Exception):
    """Base error raised when a warehouse scenario cannot be generated."""


class ScenarioCapacityError(ScenarioGenerationError):
    """Raised when a warehouse map cannot satisfy requested robot or task requirements."""


class ScenarioConfig(BaseModel):
    """Immutable configuration controlling deterministic scenario generation."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    scenario_id: ScenarioId
    seed: StrictInt = Field(ge=0)
    robot_count: StrictInt = Field(ge=0)
    task_count: StrictInt = Field(ge=0)
    allow_station_spawns: bool = True
    battery_capacity: FiniteFloat = Field(default=100.0, gt=0.0)
    initial_battery: FiniteFloat = Field(default=100.0, ge=0.0)
    low_battery_threshold: FiniteFloat = Field(default=20.0, ge=0.0)
    max_task_priority: StrictInt = Field(default=3, ge=1)
    task_arrival_window_ticks: SimulationTick = 0

    @model_validator(mode="after")
    def _validate_battery_settings(self) -> ScenarioConfig:
        if self.initial_battery > self.battery_capacity:
            msg = "initial_battery must not exceed battery_capacity."
            raise ValueError(msg)
        if self.low_battery_threshold > self.battery_capacity:
            msg = "low_battery_threshold must not exceed battery_capacity."
            raise ValueError(msg)
        return self


class WarehouseScenario(BaseModel):
    """Immutable, validated initial warehouse simulation scenario description."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    scenario_id: ScenarioId
    seed: StrictInt = Field(ge=0)
    generator_version: StrictInt = Field(default=SCENARIO_GENERATOR_VERSION, ge=1)
    config: ScenarioConfig
    warehouse_map: WarehouseMap
    robots: tuple[RobotDefinition, ...]
    tasks: tuple[TaskDefinition, ...]

    @model_validator(mode="after")
    def _validate_scenario_consistency(self) -> WarehouseScenario:
        if self.scenario_id != self.config.scenario_id:
            msg = "WarehouseScenario scenario_id must match config.scenario_id."
            raise ValueError(msg)
        if self.seed != self.config.seed:
            msg = "WarehouseScenario seed must match config.seed."
            raise ValueError(msg)
        if len(self.robots) != self.config.robot_count:
            msg = f"Expected {self.config.robot_count} robot definitions, got {len(self.robots)}."
            raise ValueError(msg)
        if len(self.tasks) != self.config.task_count:
            msg = f"Expected {self.config.task_count} task definitions, got {len(self.tasks)}."
            raise ValueError(msg)

        station_coords: set[GridCoord] = {
            *(s.position for s in self.warehouse_map.pickup_stations),
            *(s.position for s in self.warehouse_map.drop_off_stations),
        }
        seen_robot_ids: set[RobotId] = set()
        seen_spawn_coords: set[GridCoord] = set()
        for robot in self.robots:
            if robot.robot_id in seen_robot_ids:
                msg = f"Duplicate RobotId '{robot.robot_id}' in WarehouseScenario."
                raise ValueError(msg)
            seen_robot_ids.add(robot.robot_id)

            if not self.warehouse_map.is_traversable(robot.initial_position):
                msg = (
                    f"Robot '{robot.robot_id}' spawn position {robot.initial_position.as_tuple()} "
                    "must be inside bounds and traversable."
                )
                raise ValueError(msg)
            if not self.config.allow_station_spawns and robot.initial_position in station_coords:
                msg = (
                    f"Robot '{robot.robot_id}' spawn position {robot.initial_position.as_tuple()} "
                    "cannot occupy a station cell when allow_station_spawns is False."
                )
                raise ValueError(msg)
            if robot.initial_position in seen_spawn_coords:
                msg = (
                    f"Duplicate robot spawn position {robot.initial_position.as_tuple()} "
                    "in WarehouseScenario."
                )
                raise ValueError(msg)
            seen_spawn_coords.add(robot.initial_position)

        pickup_coords = {s.position for s in self.warehouse_map.pickup_stations}
        drop_off_coords = {s.position for s in self.warehouse_map.drop_off_stations}
        seen_task_ids: set[TaskId] = set()
        for task in self.tasks:
            if task.task_id in seen_task_ids:
                msg = f"Duplicate TaskId '{task.task_id}' in WarehouseScenario."
                raise ValueError(msg)
            seen_task_ids.add(task.task_id)

            if task.pickup_location not in pickup_coords:
                msg = (
                    f"Task '{task.task_id}' pickup_location {task.pickup_location.as_tuple()} "
                    "does not match any pickup station on WarehouseMap."
                )
                raise ValueError(msg)
            if task.drop_off_location not in drop_off_coords:
                msg = (
                    f"Task '{task.task_id}' drop_off_location "
                    f"{task.drop_off_location.as_tuple()} "
                    "does not match any drop-off station on WarehouseMap."
                )
                raise ValueError(msg)

        return self


def _candidate_spawn_coords(
    warehouse_map: WarehouseMap,
    *,
    allow_station_spawns: bool,
) -> list[GridCoord]:
    """Return deterministically sorted valid spawn coordinates for ``warehouse_map``."""
    excluded: set[GridCoord] = set()
    if not allow_station_spawns:
        excluded.update(s.position for s in warehouse_map.pickup_stations)
        excluded.update(s.position for s in warehouse_map.drop_off_stations)

    coords = [
        cell.coord
        for cell in warehouse_map.cells
        if cell.is_traversable and cell.coord not in excluded
    ]
    coords.sort(key=lambda c: (c.y, c.x))
    return coords


def generate_scenario(
    warehouse_map: WarehouseMap,
    config: ScenarioConfig,
) -> WarehouseScenario:
    """Deterministically generate a validated ``WarehouseScenario`` for ``warehouse_map``.

    Uses a dedicated local ``random.Random(config.seed)`` instance so global
    ``random`` state and input objects are never modified.
    """
    candidate_spawns = _candidate_spawn_coords(
        warehouse_map,
        allow_station_spawns=config.allow_station_spawns,
    )
    if config.robot_count > len(candidate_spawns):
        msg = (
            f"Requested {config.robot_count} robots, but map '{warehouse_map.map_id}' "
            f"provides only {len(candidate_spawns)} eligible spawn cell(s)."
        )
        raise ScenarioCapacityError(msg)

    pickup_stations = sorted(
        warehouse_map.pickup_stations,
        key=lambda station: station.station_id,
    )
    drop_off_stations = sorted(
        warehouse_map.drop_off_stations,
        key=lambda station: station.station_id,
    )

    if config.task_count > 0:
        if not pickup_stations:
            msg = (
                f"Requested {config.task_count} task(s), but map '{warehouse_map.map_id}' "
                "has no pickup stations."
            )
            raise ScenarioCapacityError(msg)
        if not drop_off_stations:
            msg = (
                f"Requested {config.task_count} task(s), but map '{warehouse_map.map_id}' "
                "has no drop-off stations."
            )
            raise ScenarioCapacityError(msg)

    rng = random.Random(config.seed)

    chosen_spawns = rng.sample(candidate_spawns, config.robot_count)
    robot_pad = max(2, len(str(config.robot_count)))
    robots = tuple(
        RobotDefinition(
            robot_id=RobotId(f"robot-{index:0{robot_pad}d}"),
            initial_position=spawn_coord,
            battery_capacity=config.battery_capacity,
            initial_battery=config.initial_battery,
            low_battery_threshold=config.low_battery_threshold,
        )
        for index, spawn_coord in enumerate(chosen_spawns, start=1)
    )

    task_pad = max(2, len(str(config.task_count)))
    generated_tasks: list[TaskDefinition] = []
    for index in range(1, config.task_count + 1):
        pickup_station = rng.choice(pickup_stations)
        drop_off_station = rng.choice(drop_off_stations)
        priority = rng.randint(1, config.max_task_priority)
        estimated_work = float(
            max(1, pickup_station.position.manhattan_distance(drop_off_station.position))
        )
        created_at_tick = rng.randint(0, config.task_arrival_window_ticks)
        generated_tasks.append(
            TaskDefinition(
                task_id=TaskId(f"task-{index:0{task_pad}d}"),
                pickup_location=pickup_station.position,
                drop_off_location=drop_off_station.position,
                priority=priority,
                estimated_work=estimated_work,
                created_at_tick=created_at_tick,
            )
        )

    return WarehouseScenario(
        scenario_id=config.scenario_id,
        seed=config.seed,
        generator_version=SCENARIO_GENERATOR_VERSION,
        config=config,
        warehouse_map=warehouse_map,
        robots=robots,
        tasks=tuple(generated_tasks),
    )
