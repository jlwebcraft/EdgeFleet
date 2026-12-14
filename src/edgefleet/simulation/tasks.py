"""Runtime task initialization and validated lifecycle transition helpers (Roadmap 2.7)."""

from __future__ import annotations

from collections.abc import Sequence

from pydantic import ValidationError

from edgefleet.domain.identifiers import TaskId
from edgefleet.domain.task import (
    TaskDefinition,
    TaskLifecycleError,
    TaskState,
    initialize_task_state,
)
from edgefleet.scenarios import WarehouseScenario


class TaskInitializationError(ValueError):
    """Raised when runtime task states cannot be initialized deterministically."""


class TaskStateUpdateError(ValueError):
    """Raised when a runtime task transition or cross-entity update fails."""


def initialize_tasks(definitions: Sequence[TaskDefinition]) -> tuple[TaskState, ...]:
    """Initialize a deterministic, sorted tuple of ``CREATED`` ``TaskState`` snapshots.

    Rejects duplicate ``TaskId``s and invalid ``TaskDefinition`` inputs, preserving
    each task definition's ``created_at_tick`` cleanly.
    """
    seen_ids: set[TaskId] = set()
    initialized: list[TaskState] = []

    for index, raw_defn in enumerate(definitions):
        try:
            defn = TaskDefinition.model_validate(raw_defn.model_dump())
        except ValidationError as exc:
            msg = f"Invalid TaskDefinition at index {index}: {exc}"
            raise TaskInitializationError(msg) from exc

        if defn.task_id in seen_ids:
            msg = f"Duplicate TaskId '{defn.task_id}' during task initialization."
            raise TaskInitializationError(msg)
        seen_ids.add(defn.task_id)

        try:
            initialized.append(initialize_task_state(defn))
        except TaskLifecycleError as exc:
            msg = f"Failed to initialize TaskState for '{defn.task_id}': {exc}"
            raise TaskInitializationError(msg) from exc

    initialized.sort(key=lambda state: state.task_id)
    return tuple(initialized)


def initialize_tasks_from_scenario(scenario: WarehouseScenario) -> tuple[TaskState, ...]:
    """Deterministically initialize runtime ``TaskState`` snapshots from ``WarehouseScenario``."""
    try:
        validated_scenario = WarehouseScenario.model_validate(scenario.model_dump())
    except ValidationError as exc:
        msg = f"Invalid WarehouseScenario passed to task initialization: {exc}"
        raise TaskInitializationError(msg) from exc

    return initialize_tasks(validated_scenario.tasks)
