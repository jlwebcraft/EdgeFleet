"""Immutable runtime world-state snapshot and atomic SimulationEngine adapters (Roadmap 2.6)."""

from __future__ import annotations

from collections.abc import Iterator, Sequence

from pydantic import BaseModel, ConfigDict, ValidationError, model_validator

from edgefleet.domain.events import EventCategory
from edgefleet.domain.geometry import MovementDirection
from edgefleet.domain.identifiers import (
    EventId,
    FrozenJsonField,
    FrozenJsonMap,
    RobotId,
    ScenarioId,
    TaskId,
)
from edgefleet.domain.messaging import MessageEnvelope
from edgefleet.domain.robot import RobotDefinition, RobotState
from edgefleet.domain.task import TERMINAL_TASK_STATUSES, TaskDefinition, TaskState, TaskStatus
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
from edgefleet.simulation.tasks import initialize_tasks, initialize_tasks_from_scenario


class WorldStateError(ValueError):
    """Raised when runtime world lookup, snapshot validation, or atomic updates fail."""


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

    def to_json_state(self) -> FrozenJsonMap:
        """Serialize this runtime snapshot into an immutable JSON-safe mapping."""
        return FrozenJsonMap(
            {
                "scenario_id": (self.scenario_id.root if self.scenario_id is not None else None),
                "map_id": self.warehouse_map.map_id.root,
                "width": self.warehouse_map.width,
                "height": self.warehouse_map.height,
                "sim_tick": self.sim_tick,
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
