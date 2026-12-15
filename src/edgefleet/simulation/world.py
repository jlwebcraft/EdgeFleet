"""Immutable runtime world-state snapshot and atomic SimulationEngine adapters (Roadmap 2.6)."""

from __future__ import annotations

from collections.abc import Iterator, Sequence

from pydantic import BaseModel, ConfigDict, ValidationError, model_validator

from edgefleet.domain.events import EventCategory
from edgefleet.domain.geometry import MovementDirection
from edgefleet.domain.identifiers import (
    _UNSET,
    ClaimId,
    EventId,
    FrozenJsonField,
    FrozenJsonMap,
    RobotId,
    ScenarioId,
    TaskId,
    _UnsetType,
)
from edgefleet.domain.messaging import MessageEnvelope
from edgefleet.domain.robot import (
    RobotAvailability,
    RobotDefinition,
    RobotLifecycleError,
    RobotState,
    transition_robot_availability,
)
from edgefleet.domain.task import (
    TERMINAL_TASK_STATUSES,
    TaskDefinition,
    TaskState,
    TaskStatus,
    transition_task_state,
)
from edgefleet.domain.timing import SimulationTick
from edgefleet.domain.warehouse import WarehouseMap
from edgefleet.scenarios import WarehouseScenario
from edgefleet.simulation.clock import ClockError, validate_strict_tick
from edgefleet.simulation.engine import (
    AppliedTickOutcome,
    ProposalValidationReport,
    ProposalValidator,
    ProposedAction,
    WorldSnapshot,
)
from edgefleet.simulation.events import EventDraft
from edgefleet.simulation.robots import (
    RobotStateUpdate,
    RobotStateUpdateError,
    build_updated_robot_state,
    initialize_robots,
    initialize_robots_from_scenario,
)
from edgefleet.simulation.tasks import (
    TaskStateUpdateError,
    TaskTransitionCommand,
    initialize_tasks,
    initialize_tasks_from_scenario,
)


class WorldStateError(ValueError):
    """Raised when runtime world lookup, snapshot validation, or atomic updates fail."""


class TaskTransitionOutcome(BaseModel):
    """Immutable outcome of atomically applying one or more task lifecycle transitions."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    snapshot: RuntimeWorldSnapshot
    updated_tasks: tuple[TaskState, ...]
    events: tuple[EventDraft, ...]


class RuntimeWorldSnapshot(BaseModel):
    """Immutable point-in-time snapshot of warehouse map, task references, and robots.

    Robots and task definitions are canonically sorted by identifier for deterministic
    iteration. Cross-robot destination conflicts are intentionally *not* resolved here:
    Stage 4 collision validation belongs to the injected ``ProposalValidator``.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    scenario_id: ScenarioId | None = None
    sim_tick: SimulationTick = 0
    warehouse_map: WarehouseMap
    robots: tuple[RobotState, ...] = ()
    task_definitions: tuple[TaskDefinition, ...] = ()
    task_states: tuple[TaskState, ...] = ()

    @model_validator(mode="after")
    def _validate_world_integrity(self) -> RuntimeWorldSnapshot:
        defs_by_id: dict[TaskId, TaskDefinition] = {}
        for task in self.task_definitions:
            if task.task_id in defs_by_id:
                msg = f"Duplicate TaskId '{task.task_id}' in RuntimeWorldSnapshot."
                raise ValueError(msg)
            defs_by_id[task.task_id] = task
            if not self.warehouse_map.is_traversable(task.pickup_location):
                msg = (
                    f"Task '{task.task_id}' pickup_location {task.pickup_location.as_tuple()} "
                    "must be in-bounds and traversable."
                )
                raise ValueError(msg)
            if not self.warehouse_map.is_traversable(task.drop_off_location):
                msg = (
                    f"Task '{task.task_id}' drop_off_location "
                    f"{task.drop_off_location.as_tuple()} must be in-bounds and traversable."
                )
                raise ValueError(msg)

        robots_by_id: dict[RobotId, RobotState] = {}
        robot_task_claims: dict[TaskId, RobotId] = {}
        for robot in self.robots:
            if robot.robot_id in robots_by_id:
                msg = f"Duplicate RobotId '{robot.robot_id}' in RuntimeWorldSnapshot."
                raise ValueError(msg)
            robots_by_id[robot.robot_id] = robot

            for cell_coord in robot.occupied_cells():
                if not self.warehouse_map.is_traversable(cell_coord):
                    msg = (
                        f"Robot '{robot.robot_id}' occupies non-traversable or out-of-bounds cell "
                        f"{cell_coord.as_tuple()}."
                    )
                    raise ValueError(msg)

            for waypoint in robot.current_path.waypoints:
                if not self.warehouse_map.is_traversable(waypoint):
                    msg = (
                        f"Robot '{robot.robot_id}' path waypoint {waypoint.as_tuple()} "
                        "must be in-bounds and traversable."
                    )
                    raise ValueError(msg)

            if robot.current_task_id is not None:
                if robot.current_task_id not in defs_by_id:
                    msg = (
                        f"Robot '{robot.robot_id}' references unknown task "
                        f"'{robot.current_task_id}'."
                    )
                    raise ValueError(msg)
                prior_holder = robot_task_claims.get(robot.current_task_id)
                if prior_holder is not None:
                    msg = (
                        f"Conflicting assignment: task '{robot.current_task_id}' is referenced "
                        f"by both '{prior_holder}' and '{robot.robot_id}'."
                    )
                    raise ValueError(msg)
                robot_task_claims[robot.current_task_id] = robot.robot_id

        ordered_tasks = tuple(sorted(self.task_definitions, key=lambda t: t.task_id))
        ordered_robots = tuple(sorted(self.robots, key=lambda r: r.robot_id))

        if "task_states" not in self.model_fields_set:
            resolved_task_states = initialize_tasks(ordered_tasks)
        else:
            seen_state_ids: set[TaskId] = set()
            active_owners: dict[RobotId, TaskId] = {}
            for state in self.task_states:
                if state.task_id in seen_state_ids:
                    msg = f"Duplicate TaskState TaskId '{state.task_id}' in RuntimeWorldSnapshot."
                    raise ValueError(msg)
                seen_state_ids.add(state.task_id)
                defn = defs_by_id.get(state.task_id)
                if defn is None:
                    msg = (
                        f"TaskState '{state.task_id}' has no matching TaskDefinition "
                        "in RuntimeWorldSnapshot."
                    )
                    raise ValueError(msg)
                if state.created_at_tick != defn.created_at_tick:
                    msg = (
                        f"TaskState '{state.task_id}' created_at_tick={state.created_at_tick} "
                        f"differs from TaskDefinition created_at_tick={defn.created_at_tick}."
                    )
                    raise ValueError(msg)
                if state.assigned_robot_id is not None:
                    if state.assigned_robot_id not in robots_by_id:
                        msg = (
                            f"TaskState '{state.task_id}' references unknown robot "
                            f"'{state.assigned_robot_id}'."
                        )
                        raise ValueError(msg)
                    if state.status in {
                        TaskStatus.ASSIGNED,
                        TaskStatus.ACCEPTED,
                        TaskStatus.IN_PROGRESS,
                    }:
                        prior_task = active_owners.get(state.assigned_robot_id)
                        if prior_task is not None:
                            msg = (
                                f"Robot '{state.assigned_robot_id}' holds conflicting active "
                                f"tasks '{prior_task}' and '{state.task_id}'."
                            )
                            raise ValueError(msg)
                        active_owners[state.assigned_robot_id] = state.task_id
                        assigned_robot = robots_by_id[state.assigned_robot_id]
                        if assigned_robot.current_task_id != state.task_id:
                            msg = (
                                f"Active task '{state.task_id}' assigns robot "
                                f"'{state.assigned_robot_id}', whose current_task_id is "
                                f"'{assigned_robot.current_task_id}'."
                            )
                            raise ValueError(msg)
                if state.status in TERMINAL_TASK_STATUSES and state.task_id in robot_task_claims:
                    msg = (
                        f"Terminal task '{state.task_id}' ({state.status.value}) cannot remain "
                        f"held as current_task_id by robot '{robot_task_claims[state.task_id]}'."
                    )
                    raise ValueError(msg)

            if seen_state_ids != set(defs_by_id.keys()):
                missing = sorted(set(defs_by_id.keys()) - seen_state_ids)
                msg = (
                    "RuntimeWorldSnapshot requires one TaskState per TaskDefinition; "
                    f"missing: {[m.root for m in missing]}."
                )
                raise ValueError(msg)
            resolved_task_states = tuple(sorted(self.task_states, key=lambda s: s.task_id))

        object.__setattr__(self, "task_definitions", ordered_tasks)
        object.__setattr__(self, "robots", ordered_robots)
        object.__setattr__(self, "task_states", resolved_task_states)
        return self

    @property
    def robot_ids(self) -> tuple[RobotId, ...]:
        """Return robot identifiers in deterministic ascending order."""
        return tuple(robot.robot_id for robot in self.robots)

    @property
    def task_ids(self) -> frozenset[TaskId]:
        """Return the set of known scenario task identifiers."""
        return frozenset(task.task_id for task in self.task_definitions)

    def find_robot(self, robot_id: RobotId) -> RobotState | None:
        """Return the ``RobotState`` for ``robot_id``, or ``None`` if absent."""
        for robot in self.robots:
            if robot.robot_id == robot_id:
                return robot
        return None

    def get_robot(self, robot_id: RobotId) -> RobotState:
        """Return the ``RobotState`` for ``robot_id`` or raise ``WorldStateError``."""
        robot = self.find_robot(robot_id)
        if robot is None:
            msg = f"Unknown RobotId '{robot_id}' in world snapshot."
            raise WorldStateError(msg)
        return robot

    def iter_robots(self) -> Iterator[RobotState]:
        """Yield robot states in deterministic ascending ``RobotId`` order."""
        return iter(self.robots)

    def get_task_definition(self, task_id: TaskId) -> TaskDefinition:
        """Return the ``TaskDefinition`` for ``task_id`` or raise ``WorldStateError``."""
        for task in self.task_definitions:
            if task.task_id == task_id:
                return task
        msg = f"Unknown TaskId '{task_id}' in world snapshot."
        raise WorldStateError(msg)

    def find_task(self, task_id: TaskId) -> TaskState | None:
        """Return the runtime ``TaskState`` for ``task_id``, or ``None`` if absent."""
        for state in self.task_states:
            if state.task_id == task_id:
                return state
        return None

    def get_task(self, task_id: TaskId) -> TaskState:
        """Return the runtime ``TaskState`` for ``task_id`` or raise ``WorldStateError``."""
        state = self.find_task(task_id)
        if state is None:
            msg = f"Unknown TaskId '{task_id}' in world snapshot."
            raise WorldStateError(msg)
        return state

    def iter_tasks(self) -> Iterator[TaskState]:
        """Yield runtime task states in deterministic ascending ``TaskId`` order."""
        return iter(self.task_states)

    def apply_validated_updates(
        self,
        updates: Sequence[RobotStateUpdate],
        *,
        updated_at_tick: int | None = None,
        sim_tick: int | None = None,
    ) -> RuntimeWorldSnapshot:
        """Validate a batch of ``RobotStateUpdate``s and return a new snapshot atomically.

        Builds every replacement ``RobotState`` before constructing the new snapshot so
        any validation failure leaves ``self`` completely unchanged.
        """
        try:
            target_sim_tick = self.sim_tick if sim_tick is None else validate_strict_tick(sim_tick)
        except ClockError as exc:
            msg = f"Invalid target sim_tick for batch update: {exc}"
            raise WorldStateError(msg) from exc

        if target_sim_tick < self.sim_tick:
            msg = (
                f"Target sim_tick={target_sim_tick} cannot precede current "
                f"sim_tick={self.sim_tick}."
            )
            raise WorldStateError(msg)

        known_tasks = self.task_ids
        robots_by_id: dict[RobotId, RobotState] = {r.robot_id: r for r in self.robots}
        staged_updates: dict[RobotId, RobotState] = {}

        for raw_update in updates:
            if raw_update.robot_id in staged_updates:
                msg = f"Duplicate RobotId '{raw_update.robot_id}' in atomic update batch."
                raise RobotStateUpdateError(msg)
            current = robots_by_id.get(raw_update.robot_id)
            if current is None:
                msg = f"Unknown RobotId '{raw_update.robot_id}' in update batch."
                raise RobotStateUpdateError(msg)

            default_robot_tick = (
                max(self.sim_tick, current.updated_at_tick)
                if updated_at_tick is None
                else updated_at_tick
            )
            staged_updates[raw_update.robot_id] = build_updated_robot_state(
                current,
                raw_update,
                warehouse_map=self.warehouse_map,
                known_task_ids=known_tasks,
                default_tick=default_robot_tick,
            )

        merged_robots = tuple(staged_updates.get(robot.robot_id, robot) for robot in self.robots)
        try:
            return RuntimeWorldSnapshot(
                scenario_id=self.scenario_id,
                sim_tick=target_sim_tick,
                warehouse_map=self.warehouse_map,
                robots=merged_robots,
                task_definitions=self.task_definitions,
                task_states=self.task_states,
            )
        except ValidationError as exc:
            msg = f"Atomic world snapshot replacement failed validation: {exc}"
            raise WorldStateError(msg) from exc

    def apply_task_transitions(
        self,
        commands: Sequence[TaskTransitionCommand],
        *,
        default_tick: int | None = None,
        sim_tick: int | None = None,
    ) -> TaskTransitionOutcome:
        """Atomically apply task lifecycle transitions and coupled robot references.

        Validates every command, task transition rule, tick monotonicity, and
        robot availability/ownership constraint into staged copies before building
        a replacement ``RuntimeWorldSnapshot``. Any failure leaves ``self`` intact.
        """
        try:
            target_sim_tick = self.sim_tick if sim_tick is None else validate_strict_tick(sim_tick)
        except ClockError as exc:
            msg = f"Invalid target sim_tick for task transitions: {exc}"
            raise WorldStateError(msg) from exc

        if target_sim_tick < self.sim_tick:
            msg = (
                f"Target sim_tick={target_sim_tick} cannot precede current "
                f"sim_tick={self.sim_tick}."
            )
            raise WorldStateError(msg)

        staged_tasks: dict[TaskId, TaskState] = {t.task_id: t for t in self.task_states}
        staged_robots: dict[RobotId, RobotState] = {r.robot_id: r for r in self.robots}
        seen_task_ids: set[TaskId] = set()
        updated_tasks: list[TaskState] = []
        drafts: list[EventDraft] = []

        for cmd in commands:
            if cmd.task_id in seen_task_ids:
                msg = f"Duplicate TaskId '{cmd.task_id}' in task transition batch."
                raise TaskStateUpdateError(msg)
            seen_task_ids.add(cmd.task_id)

            current_task = staged_tasks.get(cmd.task_id)
            if current_task is None:
                msg = f"Unknown TaskId '{cmd.task_id}' in task transition batch."
                raise TaskStateUpdateError(msg)

            raw_tick = (
                cmd.at_tick
                if "at_tick" in cmd.model_fields_set and cmd.at_tick is not None
                else (default_tick if default_tick is not None else self.sim_tick)
            )
            try:
                tick = validate_strict_tick(raw_tick)
            except ClockError as exc:
                msg = f"Invalid transition tick for task '{cmd.task_id}': {exc}"
                raise TaskStateUpdateError(msg) from exc

            arg_robot: RobotId | _UnsetType | None = (
                cmd.assigned_robot_id if "assigned_robot_id" in cmd.model_fields_set else _UNSET
            )
            arg_epoch: int | _UnsetType = (
                cmd.ownership_epoch
                if "ownership_epoch" in cmd.model_fields_set and cmd.ownership_epoch is not None
                else _UNSET
            )
            arg_claim: ClaimId | _UnsetType | None = (
                cmd.claim_id if "claim_id" in cmd.model_fields_set else _UNSET
            )

            next_task = transition_task_state(
                current_task,
                target_status=cmd.target_status,
                at_tick=tick,
                assigned_robot_id=arg_robot,
                ownership_epoch=arg_epoch,
                claim_id=arg_claim,
            )

            override_avail: RobotAvailability | None = (
                cmd.robot_availability if "robot_availability" in cmd.model_fields_set else None
            )

            if (
                current_task.status is TaskStatus.CREATED
                and next_task.status is TaskStatus.ASSIGNED
            ):
                owner_id = next_task.assigned_robot_id
                assert owner_id is not None
                owner_robot = staged_robots.get(owner_id)
                if owner_robot is None:
                    msg = f"Cannot assign task '{cmd.task_id}' to unknown robot '{owner_id}'."
                    raise TaskStateUpdateError(msg)
                for other_robot in staged_robots.values():
                    if other_robot.current_task_id == cmd.task_id:
                        msg = (
                            f"Conflicting assignment: task '{cmd.task_id}' is already held by "
                            f"robot '{other_robot.robot_id}'."
                        )
                        raise TaskStateUpdateError(msg)
                if owner_robot.current_task_id is not None:
                    msg = (
                        f"Robot '{owner_id}' already holds active task "
                        f"'{owner_robot.current_task_id}'."
                    )
                    raise TaskStateUpdateError(msg)
                if owner_robot.availability is not RobotAvailability.IDLE:
                    msg = (
                        f"Robot '{owner_id}' in availability '{owner_robot.availability.value}' "
                        "must be IDLE to accept explicit task assignment."
                    )
                    raise TaskStateUpdateError(msg)
                if tick < owner_robot.updated_at_tick:
                    msg = (
                        f"Task '{cmd.task_id}' transition tick={tick} precedes robot "
                        f"'{owner_id}' updated_at_tick={owner_robot.updated_at_tick}."
                    )
                    raise TaskStateUpdateError(msg)

                next_avail = (
                    override_avail if override_avail is not None else RobotAvailability.ASSIGNED
                )
                try:
                    staged_robots[owner_id] = transition_robot_availability(
                        owner_robot,
                        target_availability=next_avail,
                        at_tick=tick,
                        current_task_id=cmd.task_id,
                    )
                except (RobotLifecycleError, ValidationError) as exc:
                    msg = f"Invalid coupled robot update for '{owner_id}': {exc}"
                    raise TaskStateUpdateError(msg) from exc

            elif next_task.status in {TaskStatus.ACCEPTED, TaskStatus.IN_PROGRESS}:
                owner_id = next_task.assigned_robot_id
                assert owner_id is not None
                owner_robot = staged_robots.get(owner_id)
                if owner_robot is None:
                    msg = f"Task '{cmd.task_id}' references unknown robot '{owner_id}'."
                    raise TaskStateUpdateError(msg)
                if owner_robot.current_task_id != cmd.task_id:
                    msg = (
                        f"Robot '{owner_id}' current_task_id='{owner_robot.current_task_id}' "
                        f"does not match task '{cmd.task_id}'."
                    )
                    raise TaskStateUpdateError(msg)
                if owner_robot.availability in {
                    RobotAvailability.FAILED,
                    RobotAvailability.OFFLINE,
                }:
                    msg = (
                        f"Robot '{owner_id}' with availability "
                        f"'{owner_robot.availability.value}' cannot progress task "
                        f"'{cmd.task_id}'."
                    )
                    raise TaskStateUpdateError(msg)
                if tick < owner_robot.updated_at_tick:
                    msg = (
                        f"Task '{cmd.task_id}' transition tick={tick} precedes robot "
                        f"'{owner_id}' updated_at_tick={owner_robot.updated_at_tick}."
                    )
                    raise TaskStateUpdateError(msg)

                if override_avail is not None:
                    next_avail = override_avail
                elif (
                    next_task.status is TaskStatus.IN_PROGRESS
                    and owner_robot.availability is RobotAvailability.ASSIGNED
                ):
                    next_avail = RobotAvailability.NAVIGATING
                else:
                    next_avail = owner_robot.availability

                if next_avail != owner_robot.availability:
                    try:
                        staged_robots[owner_id] = transition_robot_availability(
                            owner_robot,
                            target_availability=next_avail,
                            at_tick=tick,
                        )
                    except (RobotLifecycleError, ValidationError) as exc:
                        msg = f"Invalid coupled robot update for '{owner_id}': {exc}"
                        raise TaskStateUpdateError(msg) from exc

            elif next_task.status in TERMINAL_TASK_STATUSES:
                if current_task.assigned_robot_id is not None:
                    owner_id = current_task.assigned_robot_id
                    owner_robot = staged_robots.get(owner_id)
                    if owner_robot is None:
                        msg = f"Task '{cmd.task_id}' references unknown robot '{owner_id}'."
                        raise TaskStateUpdateError(msg)
                    if owner_robot.current_task_id not in {cmd.task_id, None}:
                        msg = (
                            f"Robot '{owner_id}' holds conflicting task "
                            f"'{owner_robot.current_task_id}' during terminal transition."
                        )
                        raise TaskStateUpdateError(msg)
                    if tick < owner_robot.updated_at_tick:
                        msg = (
                            f"Task '{cmd.task_id}' transition tick={tick} precedes robot "
                            f"'{owner_id}' updated_at_tick={owner_robot.updated_at_tick}."
                        )
                        raise TaskStateUpdateError(msg)

                    if override_avail is not None:
                        next_avail = override_avail
                    elif owner_robot.availability in {
                        RobotAvailability.ASSIGNED,
                        RobotAvailability.NAVIGATING,
                        RobotAvailability.BLOCKED,
                    }:
                        next_avail = RobotAvailability.IDLE
                    else:
                        next_avail = owner_robot.availability

                    if (
                        owner_robot.current_task_id is not None
                        or next_avail != owner_robot.availability
                    ):
                        try:
                            if next_avail != owner_robot.availability:
                                staged_robots[owner_id] = transition_robot_availability(
                                    owner_robot,
                                    target_availability=next_avail,
                                    at_tick=tick,
                                    current_task_id=None,
                                )
                            else:
                                staged_robots[owner_id] = owner_robot.with_updates(
                                    current_task_id=None,
                                    state_version=owner_robot.state_version + 1,
                                    updated_at_tick=tick,
                                )
                        except (RobotLifecycleError, ValidationError) as exc:
                            msg = f"Invalid coupled robot release for '{owner_id}': {exc}"
                            raise TaskStateUpdateError(msg) from exc
                else:
                    if override_avail is not None:
                        msg = (
                            f"Cannot apply robot_availability when cancelling unassigned "
                            f"task '{cmd.task_id}'."
                        )
                        raise TaskStateUpdateError(msg)
                    for other_robot in staged_robots.values():
                        if other_robot.current_task_id == cmd.task_id:
                            msg = (
                                f"Robot '{other_robot.robot_id}' holds conflicting reference to "
                                f"unassigned task '{cmd.task_id}'."
                            )
                            raise TaskStateUpdateError(msg)

            staged_tasks[cmd.task_id] = next_task
            updated_tasks.append(next_task)
            drafts.append(
                EventDraft(
                    event_id=EventId(f"evt-task-{tick}-{cmd.task_id}-{next_task.status.value}"),
                    category=EventCategory.TASK_UPDATED,
                    entity_id=cmd.task_id.root,
                    data={
                        "task_id": cmd.task_id.root,
                        "from_status": current_task.status.value,
                        "to_status": next_task.status.value,
                        "assigned_robot_id": (
                            next_task.assigned_robot_id.root
                            if next_task.assigned_robot_id is not None
                            else None
                        ),
                        "ownership_epoch": next_task.ownership_epoch,
                        "sim_tick": tick,
                    },
                )
            )

        try:
            next_snapshot = RuntimeWorldSnapshot(
                scenario_id=self.scenario_id,
                sim_tick=target_sim_tick,
                warehouse_map=self.warehouse_map,
                robots=tuple(staged_robots.values()),
                task_definitions=self.task_definitions,
                task_states=tuple(staged_tasks.values()),
            )
        except ValidationError as exc:
            msg = f"Atomic task transition snapshot failed validation: {exc}"
            raise TaskStateUpdateError(msg) from exc

        return TaskTransitionOutcome(
            snapshot=next_snapshot,
            updated_tasks=tuple(updated_tasks),
            events=tuple(drafts),
        )

    def to_json_state(self) -> FrozenJsonMap:
        """Serialize this runtime snapshot into an immutable JSON-safe mapping."""
        ordered_obstacles = sorted(
            self.warehouse_map.static_obstacles,
            key=lambda obs: (obs.position.y, obs.position.x, obs.obstacle_id.root),
        )
        ordered_pickups = sorted(
            self.warehouse_map.pickup_stations,
            key=lambda st: (st.position.y, st.position.x, st.station_id.root),
        )
        ordered_dropoffs = sorted(
            self.warehouse_map.drop_off_stations,
            key=lambda st: (st.position.y, st.position.x, st.station_id.root),
        )
        return FrozenJsonMap(
            {
                "scenario_id": (self.scenario_id.root if self.scenario_id is not None else None),
                "map_id": self.warehouse_map.map_id.root,
                "width": self.warehouse_map.width,
                "height": self.warehouse_map.height,
                "sim_tick": self.sim_tick,
                "warehouse_map": {
                    "map_id": self.warehouse_map.map_id.root,
                    "width": self.warehouse_map.width,
                    "height": self.warehouse_map.height,
                    "cells": [
                        {
                            "x": cell.coord.x,
                            "y": cell.coord.y,
                            "kind": cell.kind.value,
                        }
                        for cell in self.warehouse_map.cells
                    ],
                    "static_obstacles": [
                        {
                            "obstacle_id": obs.obstacle_id.root,
                            "position": {"x": obs.position.x, "y": obs.position.y},
                            "kind": obs.kind.value,
                            "label": obs.label,
                        }
                        for obs in ordered_obstacles
                    ],
                    "pickup_stations": [
                        {
                            "station_id": st.station_id.root,
                            "position": {"x": st.position.x, "y": st.position.y},
                            "station_type": st.station_type.value,
                            "label": st.label,
                        }
                        for st in ordered_pickups
                    ],
                    "drop_off_stations": [
                        {
                            "station_id": st.station_id.root,
                            "position": {"x": st.position.x, "y": st.position.y},
                            "station_type": st.station_type.value,
                            "label": st.label,
                        }
                        for st in ordered_dropoffs
                    ],
                },
                "task_ids": [task.task_id.root for task in self.task_definitions],
                "task_states": [
                    {
                        "task_id": state.task_id.root,
                        "status": state.status.value,
                        "assigned_robot_id": (
                            state.assigned_robot_id.root
                            if state.assigned_robot_id is not None
                            else None
                        ),
                        "ownership_epoch": state.ownership_epoch,
                        "claim_id": state.claim_id.root if state.claim_id is not None else None,
                        "created_at_tick": state.created_at_tick,
                        "updated_at_tick": state.updated_at_tick,
                    }
                    for state in self.task_states
                ],
                "robots": [
                    {
                        "robot_id": robot.robot_id.root,
                        "position": {"x": robot.position.x, "y": robot.position.y},
                        "battery_level": robot.battery_level,
                        "battery_capacity": robot.battery_capacity,
                        "health": robot.health.value,
                        "availability": robot.availability.value,
                        "current_task_id": (
                            robot.current_task_id.root
                            if robot.current_task_id is not None
                            else None
                        ),
                        "current_path": {
                            "waypoints": [
                                {"x": wp.x, "y": wp.y} for wp in robot.current_path.waypoints
                            ],
                            "total_cost": robot.current_path.total_cost,
                        },
                        "state_version": robot.state_version,
                        "updated_at_tick": robot.updated_at_tick,
                    }
                    for robot in self.robots
                ],
            }
        )


class RuntimeWorldState:
    """Mutable coordinator around immutable ``RuntimeWorldSnapshot`` instances.

    Implements ``WorldSnapshotProvider`` and ``AtomicStateApplicator`` for
    ``SimulationEngine`` while keeping Stage 4 proposal/collision validation strictly
    delegated to an injected ``ProposalValidator``.
    """

    def __init__(self, snapshot: RuntimeWorldSnapshot) -> None:
        self._snapshot = snapshot

    @classmethod
    def from_scenario(
        cls,
        scenario: WarehouseScenario,
        *,
        initial_tick: int = 0,
    ) -> RuntimeWorldState:
        """Initialize a ``RuntimeWorldState`` from a validated ``WarehouseScenario``."""
        robots = initialize_robots_from_scenario(scenario, initial_tick=initial_tick)
        task_states = initialize_tasks_from_scenario(scenario)
        snapshot = RuntimeWorldSnapshot(
            scenario_id=scenario.scenario_id,
            sim_tick=initial_tick,
            warehouse_map=scenario.warehouse_map,
            robots=robots,
            task_definitions=scenario.tasks,
            task_states=task_states,
        )
        return cls(snapshot)

    @classmethod
    def from_definitions(
        cls,
        *,
        warehouse_map: WarehouseMap,
        robots: Sequence[RobotDefinition],
        tasks: Sequence[TaskDefinition] = (),
        scenario_id: ScenarioId | None = None,
        initial_tick: int = 0,
    ) -> RuntimeWorldState:
        """Initialize a ``RuntimeWorldState`` from explicit map, robot, and task definitions."""
        initialized_robots = initialize_robots(
            robots,
            warehouse_map=warehouse_map,
            initial_tick=initial_tick,
        )
        initialized_tasks = initialize_tasks(tasks)
        try:
            snapshot = RuntimeWorldSnapshot(
                scenario_id=scenario_id,
                sim_tick=initial_tick,
                warehouse_map=warehouse_map,
                robots=initialized_robots,
                task_definitions=tuple(tasks),
                task_states=initialized_tasks,
            )
        except ValidationError as exc:
            msg = f"Invalid definitions for RuntimeWorldState: {exc}"
            raise WorldStateError(msg) from exc
        return cls(snapshot)

    @property
    def snapshot(self) -> RuntimeWorldSnapshot:
        """Return the current immutable ``RuntimeWorldSnapshot``."""
        return self._snapshot

    @property
    def sim_tick(self) -> int:
        """Return the current logical simulation tick tracked by the world state."""
        return self._snapshot.sim_tick

    @property
    def warehouse_map(self) -> WarehouseMap:
        """Return the immutable ``WarehouseMap`` for this world."""
        return self._snapshot.warehouse_map

    @property
    def robots(self) -> tuple[RobotState, ...]:
        """Return all robot snapshots in deterministic ascending ``RobotId`` order."""
        return self._snapshot.robots

    @property
    def tasks(self) -> tuple[TaskState, ...]:
        """Return all runtime task states in deterministic ascending ``TaskId`` order."""
        return self._snapshot.task_states

    def find_robot(self, robot_id: RobotId) -> RobotState | None:
        """Return the current ``RobotState`` for ``robot_id``, or ``None`` if absent."""
        return self._snapshot.find_robot(robot_id)

    def get_robot(self, robot_id: RobotId) -> RobotState:
        """Return the current ``RobotState`` for ``robot_id`` or raise ``WorldStateError``."""
        return self._snapshot.get_robot(robot_id)

    def iter_robots(self) -> Iterator[RobotState]:
        """Yield current robot states in deterministic ascending ``RobotId`` order."""
        return self._snapshot.iter_robots()

    def find_task(self, task_id: TaskId) -> TaskState | None:
        """Return the current ``TaskState`` for ``task_id``, or ``None`` if absent."""
        return self._snapshot.find_task(task_id)

    def get_task(self, task_id: TaskId) -> TaskState:
        """Return the current ``TaskState`` for ``task_id`` or raise ``WorldStateError``."""
        return self._snapshot.get_task(task_id)

    def iter_tasks(self) -> Iterator[TaskState]:
        """Yield current task states in deterministic ascending ``TaskId`` order."""
        return self._snapshot.iter_tasks()

    def capture_world_state(self, tick: int) -> FrozenJsonField:
        """Implement ``WorldSnapshotProvider`` for ``SimulationEngine`` Stage 1."""
        if tick != self._snapshot.sim_tick:
            msg = (
                f"World state tick mismatch during snapshot capture: "
                f"requested tick={tick}, current sim_tick={self._snapshot.sim_tick}."
            )
            raise WorldStateError(msg)
        return self._snapshot.to_json_state()

    def apply_state_updates(
        self,
        updates: Sequence[RobotStateUpdate],
        *,
        updated_at_tick: int | None = None,
        sim_tick: int | None = None,
    ) -> RuntimeWorldSnapshot:
        """Atomically apply a validated batch of ``RobotStateUpdate``s.

        Leaves the existing ``snapshot`` untouched if any update in the batch fails.
        """
        next_snapshot = self._snapshot.apply_validated_updates(
            updates,
            updated_at_tick=updated_at_tick,
            sim_tick=sim_tick,
        )
        self._snapshot = next_snapshot
        return next_snapshot

    def apply_task_transitions(
        self,
        commands: Sequence[TaskTransitionCommand],
        *,
        at_tick: int | None = None,
        sim_tick: int | None = None,
    ) -> TaskTransitionOutcome:
        """Atomically apply explicit task transitions and update coupled robot states.

        Leaves ``self.snapshot`` completely unchanged if any validation fails.
        """
        outcome = self._snapshot.apply_task_transitions(
            commands,
            default_tick=at_tick,
            sim_tick=sim_tick,
        )
        self._snapshot = outcome.snapshot
        return outcome

    def transition_task(
        self,
        task_id: TaskId,
        *,
        target_status: TaskStatus,
        at_tick: int | None = None,
        assigned_robot_id: RobotId | _UnsetType | None = _UNSET,
        ownership_epoch: int | _UnsetType = _UNSET,
        claim_id: ClaimId | _UnsetType | None = _UNSET,
        robot_availability: RobotAvailability | _UnsetType = _UNSET,
    ) -> TaskTransitionOutcome:
        """Validate and apply one explicit task lifecycle transition atomically."""
        cmd = TaskTransitionCommand.from_args(
            task_id=task_id,
            target_status=target_status,
            at_tick=at_tick,
            assigned_robot_id=assigned_robot_id,
            ownership_epoch=ownership_epoch,
            claim_id=claim_id,
            robot_availability=robot_availability,
        )
        return self.apply_task_transitions((cmd,), at_tick=at_tick)

    def assign_task(
        self,
        task_id: TaskId,
        *,
        robot_id: RobotId,
        at_tick: int | None = None,
        ownership_epoch: int | _UnsetType = _UNSET,
        claim_id: ClaimId | _UnsetType | None = _UNSET,
    ) -> TaskTransitionOutcome:
        """Explicitly assign ``task_id`` to caller-specified ``robot_id`` atomically."""
        return self.transition_task(
            task_id,
            target_status=TaskStatus.ASSIGNED,
            at_tick=at_tick,
            assigned_robot_id=robot_id,
            ownership_epoch=ownership_epoch,
            claim_id=claim_id,
        )

    def validate_and_apply_proposals(
        self,
        proposals: Sequence[ProposedAction],
        *,
        validator: ProposalValidator | None,
        outbound_messages: Sequence[MessageEnvelope] = (),
    ) -> tuple[ProposalValidationReport, AppliedTickOutcome]:
        """Run an injected ``ProposalValidator`` and commit only its accepted actions.

        Cross-robot conflicts (such as duplicate destinations) are delegated strictly to
        ``validator`` without silent winner selection.
        """
        if validator is None:
            msg = "A valid ProposalValidator is required to validate proposed actions."
            raise WorldStateError(msg)

        tick = self._snapshot.sim_tick
        proposal_tuple = tuple(proposals)
        snapshot_envelope = WorldSnapshot(
            sim_tick=tick,
            state=self.capture_world_state(tick),
            injected_events=(),
        )
        report = validator.validate_proposals(tick, snapshot_envelope, proposal_tuple)
        self._verify_validation_report_partition(
            submitted=proposal_tuple,
            report=report,
        )
        outcome = self.apply_tick(tick, report.accepted_actions, tuple(outbound_messages))
        return report, outcome

    def apply_tick(
        self,
        tick: int,
        accepted_actions: tuple[ProposedAction, ...],
        outbound_messages: tuple[MessageEnvelope, ...],
    ) -> AppliedTickOutcome:
        """Implement Stage 5 ``AtomicStateApplicator`` for ``SimulationEngine``.

        Validates every accepted action's tick, robot identity, destination bounds,
        and map traversability, constructs all replacement ``RobotState`` snapshots,
        and atomically commits them together with ``sim_tick = tick + 1``.
        """
        _ = outbound_messages  # Queued delivery adapters belong to Phase 5.
        try:
            validated_tick = validate_strict_tick(tick)
        except ClockError as exc:
            msg = f"Invalid tick passed to apply_tick: {exc}"
            raise WorldStateError(msg) from exc

        if validated_tick != self._snapshot.sim_tick:
            msg = (
                f"Atomic apply tick mismatch: got tick={validated_tick}, "
                f"expected current sim_tick={self._snapshot.sim_tick}."
            )
            raise WorldStateError(msg)

        updates: list[RobotStateUpdate] = []
        drafts: list[EventDraft] = []
        seen_robots: set[RobotId] = set()
        known_tasks = self._snapshot.task_ids

        for action in accepted_actions:
            if action.sim_tick != validated_tick:
                msg = (
                    f"Action for robot '{action.robot_id}' targets tick={action.sim_tick}, "
                    f"expected {validated_tick}."
                )
                raise WorldStateError(msg)
            if action.robot_id in seen_robots:
                msg = f"Duplicate accepted action for robot '{action.robot_id}' at tick {tick}."
                raise WorldStateError(msg)
            seen_robots.add(action.robot_id)

            robot = self._snapshot.get_robot(action.robot_id)
            try:
                destination = robot.position.step(action.direction)
            except ValidationError as exc:
                msg = (
                    f"Robot '{action.robot_id}' step {action.direction.value} from "
                    f"{robot.position.as_tuple()} produced an out-of-bounds coordinate."
                )
                raise WorldStateError(msg) from exc

            if action.target_cell is not None and action.target_cell != destination:
                msg = (
                    f"Action for robot '{action.robot_id}' specifies target_cell="
                    f"{action.target_cell.as_tuple()}, which conflicts with direction "
                    f"{action.direction.value} -> {destination.as_tuple()}."
                )
                raise WorldStateError(msg)

            if action.task_id is not None and action.task_id not in known_tasks:
                msg = (
                    f"Action for robot '{action.robot_id}' references unknown task "
                    f"'{action.task_id}'."
                )
                raise WorldStateError(msg)

            updates.append(
                RobotStateUpdate(
                    robot_id=action.robot_id,
                    position=destination,
                    updated_at_tick=validated_tick,
                )
            )
            drafts.append(
                EventDraft(
                    event_id=EventId(f"evt-tick-{validated_tick}-{action.robot_id}"),
                    category=(
                        EventCategory.ROBOT_WAITED
                        if action.direction is MovementDirection.WAIT
                        else EventCategory.ROBOT_MOVED
                    ),
                    entity_id=action.robot_id.root,
                    data={
                        "from": [robot.position.x, robot.position.y],
                        "to": [destination.x, destination.y],
                        "direction": action.direction.value,
                    },
                )
            )

        self._snapshot = self._snapshot.apply_validated_updates(
            updates,
            updated_at_tick=validated_tick,
            sim_tick=validated_tick + 1,
        )
        return AppliedTickOutcome(events=tuple(drafts))

    @staticmethod
    def _verify_validation_report_partition(
        *,
        submitted: tuple[ProposedAction, ...],
        report: ProposalValidationReport,
    ) -> None:
        submitted_ids = [action.robot_id for action in submitted]
        if len(set(submitted_ids)) != len(submitted_ids):
            msg = "Submitted proposals contain duplicate robot_id entries."
            raise WorldStateError(msg)

        accepted_ids = [action.robot_id for action in report.accepted_actions]
        rejected_ids = [item.action.robot_id for item in report.rejected_actions]

        if len(set(accepted_ids)) != len(accepted_ids) or len(set(rejected_ids)) != len(
            rejected_ids
        ):
            msg = "Validation report contains duplicate robot_id entries."
            raise WorldStateError(msg)

        if set(accepted_ids) & set(rejected_ids):
            msg = "Validation report both accepted and rejected the same robot_id."
            raise WorldStateError(msg)

        if set(accepted_ids) | set(rejected_ids) != set(submitted_ids):
            msg = "Validation report does not partition all submitted proposals."
            raise WorldStateError(msg)
