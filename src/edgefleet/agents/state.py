"""Versioned local state snapshots and peer-state freshness detection (Roadmap 3.4)."""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from enum import StrEnum
from types import MappingProxyType
from typing import TypeVar

from pydantic import BaseModel, ConfigDict, ValidationError, field_validator, model_validator

from edgefleet.agents.perception import LocalPerception, PerceivedRobot
from edgefleet.domain.identifiers import RobotId
from edgefleet.domain.robot import RobotState
from edgefleet.domain.timing import SimulationTick
from edgefleet.simulation.clock import ClockError, validate_strict_tick

_ExpectedT = TypeVar("_ExpectedT")


class StateVersionError(ValueError):
    """Raised when versioned state ingestion or local snapshot assembly detects a conflict."""


class StateFreshnessStatus(StrEnum):
    """Deterministic classification produced when ingesting a versioned robot state."""

    ACCEPTED = "accepted"
    DUPLICATE = "duplicate"
    STALE = "stale"


def _require_type(value: object, expected_type: type[_ExpectedT], *, label: str) -> _ExpectedT:
    if not isinstance(value, expected_type):
        msg = f"{label} must be a {expected_type.__name__} instance, got {type(value).__name__}."
        raise StateVersionError(msg)
    return value


def classify_versioned_state_update(
    *,
    subject_label: str,
    current_version: int,
    current_updated_at_tick: int,
    current_payload: dict[str, object],
    incoming_version: int,
    incoming_updated_at_tick: int,
    incoming_payload: dict[str, object],
) -> StateFreshnessStatus:
    """Compare monotonic ``state_version`` and ``updated_at_tick`` for freshness or conflict."""
    if incoming_version < current_version:
        return StateFreshnessStatus.STALE

    if incoming_version == current_version:
        if incoming_payload == current_payload:
            return StateFreshnessStatus.DUPLICATE
        if incoming_updated_at_tick != current_updated_at_tick:
            msg = (
                f"Contradictory update for {subject_label} at state_version={incoming_version}: "
                f"conflicting updated_at_tick {incoming_updated_at_tick} != "
                f"{current_updated_at_tick}."
            )
            raise StateVersionError(msg)
        msg = (
            f"Contradictory update for {subject_label} at state_version={incoming_version}: "
            "source state content differs at the same state_version."
        )
        raise StateVersionError(msg)

    if incoming_updated_at_tick < current_updated_at_tick:
        msg = (
            f"Regressive updated_at_tick={incoming_updated_at_tick} for {subject_label} at "
            f"higher state_version={incoming_version} (previous updated_at_tick="
            f"{current_updated_at_tick})."
        )
        raise StateVersionError(msg)

    return StateFreshnessStatus.ACCEPTED


class PeerStateSnapshot(BaseModel):
    """Latest accepted immutable observation of a peer robot paired with observation time."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    state: PerceivedRobot
    observed_at_tick: SimulationTick

    @field_validator("state", mode="before")
    @classmethod
    def _revalidate_peer_state(cls, value: object) -> object:
        if isinstance(value, PerceivedRobot):
            return PerceivedRobot.model_validate(value.model_dump())
        return value

    @model_validator(mode="after")
    def _validate_observation_ticks(self) -> PeerStateSnapshot:
        if self.state.updated_at_tick > self.observed_at_tick:
            msg = (
                f"Peer '{self.state.robot_id}' source updated_at_tick="
                f"{self.state.updated_at_tick} cannot exceed observed_at_tick="
                f"{self.observed_at_tick}."
            )
            raise ValueError(msg)
        return self

    def to_canonical_json(self, *, indent: int | None = 2) -> str:
        """Serialize this peer snapshot into deterministic sorted-key JSON."""
        return json.dumps(self.model_dump(mode="json"), sort_keys=True, indent=indent)


class LocalStateSnapshot(BaseModel):
    """Immutable snapshot of one agent's own latest state and cached peer observations."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    robot_id: RobotId
    sim_tick: SimulationTick
    local_state: RobotState
    peer_states: tuple[PeerStateSnapshot, ...] = ()

    @field_validator("local_state", mode="before")
    @classmethod
    def _revalidate_local_state(cls, value: object) -> object:
        if isinstance(value, RobotState):
            return RobotState.model_validate(value.model_dump())
        return value

    @field_validator("peer_states", mode="before")
    @classmethod
    def _revalidate_peer_states(cls, value: object) -> object:
        if isinstance(value, Iterable) and not isinstance(value, (str, bytes, bytearray, Mapping)):
            return tuple(
                PeerStateSnapshot.model_validate(item.model_dump())
                if isinstance(item, PeerStateSnapshot)
                else item
                for item in value
            )
        return value

    @model_validator(mode="after")
    def _validate_snapshot_consistency(self) -> LocalStateSnapshot:
        if self.local_state.robot_id != self.robot_id:
            msg = (
                f"LocalStateSnapshot local_state.robot_id '{self.local_state.robot_id}' "
                f"does not match owning robot_id '{self.robot_id}'."
            )
            raise ValueError(msg)
        if self.local_state.updated_at_tick > self.sim_tick:
            msg = (
                f"LocalStateSnapshot local_state updated_at_tick="
                f"{self.local_state.updated_at_tick} cannot exceed sim_tick={self.sim_tick}."
            )
            raise ValueError(msg)

        seen_peer_ids: set[RobotId] = set()
        for peer in self.peer_states:
            peer_id = peer.state.robot_id
            if peer_id == self.robot_id:
                msg = f"LocalStateSnapshot peer_states must exclude owner '{self.robot_id}'."
                raise ValueError(msg)
            if peer_id in seen_peer_ids:
                msg = f"Duplicate peer RobotId '{peer_id}' in LocalStateSnapshot."
                raise ValueError(msg)
            seen_peer_ids.add(peer_id)
            if peer.state.updated_at_tick > peer.observed_at_tick:
                msg = (
                    f"Peer '{peer_id}' source updated_at_tick={peer.state.updated_at_tick} "
                    f"cannot exceed observed_at_tick={peer.observed_at_tick}."
                )
                raise ValueError(msg)
            if peer.observed_at_tick > self.sim_tick:
                msg = (
                    f"Peer '{peer_id}' observed_at_tick={peer.observed_at_tick} cannot exceed "
                    f"enclosing snapshot sim_tick={self.sim_tick}."
                )
                raise ValueError(msg)

        ordered_peers = tuple(sorted(self.peer_states, key=lambda item: item.state.robot_id))
        object.__setattr__(self, "peer_states", ordered_peers)
        return self

    @property
    def peer_ids(self) -> tuple[RobotId, ...]:
        """Return known peer identifiers in deterministic ascending ``RobotId`` order."""
        return tuple(peer.state.robot_id for peer in self.peer_states)

    def find_peer(self, robot_id: RobotId) -> PeerStateSnapshot | None:
        """Return the cached ``PeerStateSnapshot`` for ``robot_id``, or ``None``."""
        for peer in self.peer_states:
            if peer.state.robot_id == robot_id:
                return peer
        return None

    def to_canonical_json(self, *, indent: int | None = 2) -> str:
        """Serialize this local snapshot into deterministic sorted-key JSON."""
        return json.dumps(self.model_dump(mode="json"), sort_keys=True, indent=indent)


class PeerStateCache:
    """Private agent-local cache enforcing monotonic versioning for peer observations."""

    def __init__(self, *, owner_id: RobotId) -> None:
        self._owner_id: RobotId = _require_type(owner_id, RobotId, label="owner_id")
        self._entries: dict[RobotId, PeerStateSnapshot] = {}

    @property
    def owner_id(self) -> RobotId:
        """Return the ``RobotId`` owning this isolated peer-state cache."""
        return self._owner_id

    @staticmethod
    def _validate_observation(observation: object, *, owner_id: RobotId) -> PerceivedRobot:
        raw_obs = _require_type(observation, PerceivedRobot, label="observation")
        try:
            validated = PerceivedRobot.model_validate(raw_obs.model_dump())
        except ValidationError as exc:
            msg = f"Invalid PerceivedRobot supplied to PeerStateCache: {exc}"
            raise StateVersionError(msg) from exc
        if validated.robot_id == owner_id:
            msg = f"PeerStateCache for '{owner_id}' cannot ingest self observation."
            raise StateVersionError(msg)
        return validated

    def _ingest_against(
        self,
        entries: dict[RobotId, PeerStateSnapshot],
        observation: PerceivedRobot,
        *,
        observed_at_tick: int,
    ) -> StateFreshnessStatus:
        validated_obs = self._validate_observation(observation, owner_id=self._owner_id)
        try:
            validated_tick = validate_strict_tick(observed_at_tick)
        except ClockError as exc:
            msg = f"Invalid observed_at_tick for peer '{validated_obs.robot_id}': {exc}"
            raise StateVersionError(msg) from exc

        if validated_obs.updated_at_tick > validated_tick:
            msg = (
                f"Peer '{validated_obs.robot_id}' source updated_at_tick="
                f"{validated_obs.updated_at_tick} exceeds observed_at_tick={validated_tick}."
            )
            raise StateVersionError(msg)

        existing = entries.get(validated_obs.robot_id)
        if existing is None:
            entries[validated_obs.robot_id] = PeerStateSnapshot(
                state=validated_obs,
                observed_at_tick=validated_tick,
            )
            return StateFreshnessStatus.ACCEPTED

        status = classify_versioned_state_update(
            subject_label=f"peer '{validated_obs.robot_id}'",
            current_version=existing.state.state_version,
            current_updated_at_tick=existing.state.updated_at_tick,
            current_payload=existing.state.model_dump(),
            incoming_version=validated_obs.state_version,
            incoming_updated_at_tick=validated_obs.updated_at_tick,
            incoming_payload=validated_obs.model_dump(),
        )
        if status is StateFreshnessStatus.STALE:
            return StateFreshnessStatus.STALE

        if status is StateFreshnessStatus.DUPLICATE:
            if validated_tick > existing.observed_at_tick:
                entries[validated_obs.robot_id] = PeerStateSnapshot(
                    state=existing.state,
                    observed_at_tick=validated_tick,
                )
            return StateFreshnessStatus.DUPLICATE

        if validated_tick < existing.observed_at_tick:
            msg = (
                f"Regressive observed_at_tick={validated_tick} for peer "
                f"'{validated_obs.robot_id}' (previous observed_at_tick="
                f"{existing.observed_at_tick})."
            )
            raise StateVersionError(msg)

        entries[validated_obs.robot_id] = PeerStateSnapshot(
            state=validated_obs,
            observed_at_tick=validated_tick,
        )
        return StateFreshnessStatus.ACCEPTED

    def ingest(
        self,
        observation: PerceivedRobot,
        *,
        observed_at_tick: int,
    ) -> StateFreshnessStatus:
        """Ingest one peer observation atomically according to version freshness rules.

        For ``DUPLICATE`` observations carrying an identical source ``PerceivedRobot``
        at a strictly later ``observed_at_tick``, ``observed_at_tick`` advances without
        replacing or altering ``state.state_version`` or ``state.updated_at_tick``.
        """
        staged = dict(self._entries)
        status = self._ingest_against(staged, observation, observed_at_tick=observed_at_tick)
        self._entries = staged
        return status

    def ingest_perception(
        self,
        perception: LocalPerception,
        *,
        local_state: RobotState,
    ) -> tuple[Mapping[RobotId, StateFreshnessStatus], LocalStateSnapshot]:
        """Atomically validate and ingest all nearby peers from one ``LocalPerception``."""
        raw_perception = _require_type(perception, LocalPerception, label="perception")
        try:
            validated_perception = LocalPerception.model_validate(raw_perception.model_dump())
        except ValidationError as exc:
            msg = f"Invalid LocalPerception supplied to ingest_perception(): {exc}"
            raise StateVersionError(msg) from exc

        if validated_perception.observer_id != self._owner_id:
            msg = (
                f"PeerStateCache owned by '{self._owner_id}' cannot ingest perception "
                f"for '{validated_perception.observer_id}'."
            )
            raise StateVersionError(msg)

        validated_local_state = _require_type(local_state, RobotState, label="local_state")
        staged = dict(self._entries)
        statuses: dict[RobotId, StateFreshnessStatus] = {}
        for peer in validated_perception.nearby_robots:
            statuses[peer.robot_id] = self._ingest_against(
                staged,
                peer,
                observed_at_tick=validated_perception.sim_tick,
            )

        ordered_peers = tuple(sorted(staged.values(), key=lambda item: item.state.robot_id))
        try:
            snapshot = LocalStateSnapshot(
                robot_id=self._owner_id,
                sim_tick=validated_perception.sim_tick,
                local_state=validated_local_state,
                peer_states=ordered_peers,
            )
        except ValidationError as exc:
            msg = f"Failed to assemble LocalStateSnapshot for '{self._owner_id}': {exc}"
            raise StateVersionError(msg) from exc

        self._entries = staged
        ordered_statuses = {rid: statuses[rid] for rid in sorted(statuses)}
        return (MappingProxyType(ordered_statuses), snapshot)

    def get(self, robot_id: RobotId) -> PeerStateSnapshot | None:
        """Return the latest cached ``PeerStateSnapshot`` for ``robot_id``, or ``None``."""
        return self._entries.get(robot_id)

    def snapshots(self) -> tuple[PeerStateSnapshot, ...]:
        """Return an immutable snapshot tuple ordered by ascending peer ``RobotId``."""
        return tuple(sorted(self._entries.values(), key=lambda item: item.state.robot_id))

    def build_local_snapshot(
        self,
        *,
        local_state: RobotState,
        sim_tick: int,
    ) -> LocalStateSnapshot:
        """Assemble an immutable ``LocalStateSnapshot`` from ``local_state`` and cached peers."""
        validated_local_state = _require_type(local_state, RobotState, label="local_state")
        try:
            validated_tick = validate_strict_tick(sim_tick)
            return LocalStateSnapshot(
                robot_id=self._owner_id,
                sim_tick=validated_tick,
                local_state=validated_local_state,
                peer_states=self.snapshots(),
            )
        except (ClockError, ValidationError) as exc:
            msg = f"Failed to construct LocalStateSnapshot for '{self._owner_id}': {exc}"
            raise StateVersionError(msg) from exc
