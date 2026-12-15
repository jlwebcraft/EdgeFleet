"""Robot-agent abstraction, local perception, and decision-policy contracts (Phase 3)."""

from __future__ import annotations

from edgefleet.agents.intent import IntentStatus, LocalIntent
from edgefleet.agents.perception import (
    DEFAULT_PERCEPTION_RADIUS,
    CellOccupancyStatus,
    LocalPerception,
    PerceivedCell,
    PerceivedRobot,
    PerceptionConfig,
    PerceptionError,
    build_local_perception,
)
from edgefleet.agents.robot import (
    AgentConfigurationError,
    AgentDecisionError,
    AgentDecisionPolicy,
    AgentError,
    DefaultWaitPolicy,
    RobotAgent,
)

__all__ = [
    "DEFAULT_PERCEPTION_RADIUS",
    "AgentConfigurationError",
    "AgentDecisionError",
    "AgentDecisionPolicy",
    "AgentError",
    "CellOccupancyStatus",
    "DefaultWaitPolicy",
    "IntentStatus",
    "LocalIntent",
    "LocalPerception",
    "PerceivedCell",
    "PerceivedRobot",
    "PerceptionConfig",
    "PerceptionError",
    "RobotAgent",
    "build_local_perception",
]
