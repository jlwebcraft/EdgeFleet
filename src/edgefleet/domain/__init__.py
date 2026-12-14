"""Typed, immutable domain models for EdgeFleet warehouse simulation and coordination."""

from __future__ import annotations

from edgefleet.domain.events import EventCategory, SimulationEvent
from edgefleet.domain.geometry import CARDINAL_DIRECTIONS, GridCoord, MovementDirection
from edgefleet.domain.identifiers import (
    ClaimId,
    ConfigurationId,
    DomainIdentifier,
    EventId,
    FiniteFloat,
    FrozenJsonField,
    FrozenJsonMap,
    JsonInputValue,
    JsonScalar,
    JsonValue,
    MapId,
    MessageId,
    ObstacleId,
    PositiveFiniteFloat,
    ReservationId,
    RobotId,
    ScenarioId,
    StationId,
    TaskId,
)
from edgefleet.domain.messaging import MessageEnvelope, MessageType
from edgefleet.domain.navigation import Path
from edgefleet.domain.reservation import (
    EdgeReservation,
    UndirectedEdge,
    VertexReservation,
    normalize_edge,
)
from edgefleet.domain.robot import (
    FootprintModel,
    RobotAvailability,
    RobotDefinition,
    RobotHealthStatus,
    RobotState,
    SingleCellFootprint,
)
from edgefleet.domain.task import TaskDefinition, TaskState, TaskStatus
from edgefleet.domain.timing import (
    PositiveSimulationTick,
    SimulationTick,
    SimulationTimeContract,
)
from edgefleet.domain.warehouse import (
    Cell,
    CellKind,
    DynamicObstacle,
    ObstacleKind,
    StaticObstacle,
    Station,
    StationType,
    WarehouseMap,
)

__all__ = [
    "CARDINAL_DIRECTIONS",
    "Cell",
    "CellKind",
    "ClaimId",
    "ConfigurationId",
    "DomainIdentifier",
    "DynamicObstacle",
    "EdgeReservation",
    "EventCategory",
    "EventId",
    "FiniteFloat",
    "FootprintModel",
    "FrozenJsonField",
    "FrozenJsonMap",
    "GridCoord",
    "JsonInputValue",
    "JsonScalar",
    "JsonValue",
    "MapId",
    "MessageEnvelope",
    "MessageId",
    "MessageType",
    "MovementDirection",
    "ObstacleId",
    "ObstacleKind",
    "Path",
    "PositiveFiniteFloat",
    "PositiveSimulationTick",
    "ReservationId",
    "RobotAvailability",
    "RobotDefinition",
    "RobotHealthStatus",
    "RobotId",
    "RobotState",
    "ScenarioId",
    "SimulationEvent",
    "SimulationTick",
    "SimulationTimeContract",
    "SingleCellFootprint",
    "StaticObstacle",
    "Station",
    "StationId",
    "StationType",
    "TaskDefinition",
    "TaskId",
    "TaskState",
    "TaskStatus",
    "UndirectedEdge",
    "VertexReservation",
    "WarehouseMap",
    "normalize_edge",
]
