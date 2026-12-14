"""Unit tests for versioned JSON warehouse-map loading and validation (Roadmap 2.3)."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from edgefleet.domain.geometry import GridCoord
from edgefleet.domain.identifiers import MapId, ObstacleId, StationId
from edgefleet.domain.warehouse import CellKind, StationType, WarehouseMap
from edgefleet.maps import (
    SUPPORTED_MAP_SCHEMA_VERSION,
    MapFileError,
    MapLoadError,
    MapParseError,
    MapSchemaError,
    MapValidationError,
    load_map_from_file,
    load_map_from_json,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
EXAMPLE_MAP_PATH = REPO_ROOT / "examples" / "maps" / "warehouse_5x4.json"


def _valid_2x3_payload() -> dict[str, object]:
    return {
        "schema_version": SUPPORTED_MAP_SCHEMA_VERSION,
        "map_id": "test-2x3",
        "width": 2,
        "height": 3,
        "cells": [
            {"coord": {"x": 0, "y": 0}, "kind": "traversable"},
            {"coord": {"x": 1, "y": 0}, "kind": "traversable"},
            {"coord": {"x": 0, "y": 1}, "kind": "obstacle"},
            {"coord": {"x": 1, "y": 1}, "kind": "traversable"},
            {"coord": {"x": 0, "y": 2}, "kind": "traversable"},
            {"coord": {"x": 1, "y": 2}, "kind": "traversable"},
        ],
        "static_obstacles": [
            {"obstacle_id": "obs-1", "position": {"x": 0, "y": 1}, "label": "pillar"},
        ],
        "pickup_stations": [
            {
                "station_id": "p-1",
                "position": {"x": 0, "y": 0},
                "station_type": "pickup",
            },
        ],
        "drop_off_stations": [
            {
                "station_id": "d-1",
                "position": {"x": 1, "y": 2},
                "station_type": "dropoff",
            },
        ],
    }


def test_load_example_non_square_map_file_and_repeatability() -> None:
    assert EXAMPLE_MAP_PATH.is_file()
    loaded_first = load_map_from_file(EXAMPLE_MAP_PATH)
    loaded_second = load_map_from_file(str(EXAMPLE_MAP_PATH))

    assert isinstance(loaded_first, WarehouseMap)
    assert loaded_first == loaded_second
    assert loaded_first.map_id == MapId("demo-warehouse-5x4")
    assert loaded_first.width == 5
    assert loaded_first.height == 4
    assert len(loaded_first.cells) == 20

    # Verify non-square x/y bounds and row-major alignment.
    assert loaded_first.in_bounds(GridCoord(x=4, y=0)) is True
    assert loaded_first.in_bounds(GridCoord(x=0, y=4)) is False
    assert loaded_first.is_traversable(GridCoord(x=0, y=0)) is True
    assert loaded_first.is_traversable(GridCoord(x=2, y=1)) is False
    assert loaded_first.cell_at(GridCoord(x=2, y=1)).kind is CellKind.OBSTACLE

    assert [obs.obstacle_id for obs in loaded_first.static_obstacles] == [
        ObstacleId("obs-rack-1"),
        ObstacleId("obs-rack-2"),
    ]
    assert [st.station_id for st in loaded_first.pickup_stations] == [
        StationId("pickup-nw"),
        StationId("pickup-sw"),
    ]
    assert [st.station_id for st in loaded_first.drop_off_stations] == [
        StationId("dropoff-ne"),
        StationId("dropoff-se"),
    ]
    assert loaded_first.pickup_stations[0].station_type is StationType.PICKUP
    assert loaded_first.drop_off_stations[0].station_type is StationType.DROPOFF


def test_load_map_from_json_text() -> None:
    payload = _valid_2x3_payload()
    warehouse = load_map_from_json(json.dumps(payload))

    assert warehouse.width == 2
    assert warehouse.height == 3
    assert warehouse.in_bounds(GridCoord(x=1, y=2)) is True
    assert warehouse.in_bounds(GridCoord(x=2, y=1)) is False
    assert warehouse.is_traversable(GridCoord(x=0, y=1)) is False


@pytest.mark.parametrize(
    ("raw_text", "expected_fragment"),
    [
        ("{not valid json", "Malformed warehouse map JSON"),
        ("[]", "must be a JSON object"),
        ('{"schema_version": 1, "schema_version": 1}', "Duplicate JSON object key"),
        ('{"schema_version": NaN}', "Non-finite JSON constant"),
        ('{"schema_version": Infinity}', "Non-finite JSON constant"),
    ],
)
def test_malformed_and_non_strict_json_rejected(raw_text: str, expected_fragment: str) -> None:
    loaded: WarehouseMap | None = None
    with pytest.raises(MapParseError, match=expected_fragment):
        loaded = load_map_from_json(raw_text)
    assert loaded is None


def test_non_string_json_input_rejected() -> None:
    with pytest.raises(MapParseError, match="Malformed warehouse map JSON"):
        load_map_from_json(123)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "missing_key",
    [
        "schema_version",
        "map_id",
        "width",
        "height",
        "cells",
        "static_obstacles",
        "pickup_stations",
        "drop_off_stations",
    ],
)
def test_missing_required_fields_rejected(missing_key: str) -> None:
    payload = _valid_2x3_payload()
    del payload[missing_key]
    with pytest.raises(MapSchemaError, match=missing_key):
        load_map_from_json(json.dumps(payload))


@pytest.mark.parametrize("bad_version", [0, 2, 99, True, "1"])
def test_unsupported_or_invalid_schema_version_rejected(bad_version: object) -> None:
    payload = _valid_2x3_payload()
    payload["schema_version"] = bad_version
    with pytest.raises(MapSchemaError, match="schema_version"):
        load_map_from_json(json.dumps(payload))


def test_invalid_dimensions_and_coordinates_rejected() -> None:
    bad_width = _valid_2x3_payload()
    bad_width["width"] = 0
    with pytest.raises(MapValidationError, match="width"):
        load_map_from_json(json.dumps(bad_width))

    bad_height = _valid_2x3_payload()
    bad_height["height"] = -2
    with pytest.raises(MapValidationError, match="height"):
        load_map_from_json(json.dumps(bad_height))

    neg_coord = _valid_2x3_payload()
    cells = copy.deepcopy(neg_coord["cells"])
    assert isinstance(cells, list)
    cells[0] = {"coord": {"x": -1, "y": 0}, "kind": "traversable"}
    neg_coord["cells"] = cells
    with pytest.raises(MapValidationError, match=r"cells\.0\.coord\.x"):
        load_map_from_json(json.dumps(neg_coord))

    oob_coord = _valid_2x3_payload()
    oob_cells = copy.deepcopy(oob_coord["cells"])
    assert isinstance(oob_cells, list)
    oob_cells[1] = {"coord": {"x": 2, "y": 0}, "kind": "traversable"}
    oob_coord["cells"] = oob_cells
    with pytest.raises(MapValidationError, match="out of bounds"):
        load_map_from_json(json.dumps(oob_coord))


def test_cell_coverage_duplicates_and_invalid_kinds_rejected() -> None:
    incomplete = _valid_2x3_payload()
    incomplete_cells = copy.deepcopy(incomplete["cells"])
    assert isinstance(incomplete_cells, list)
    incomplete_cells.pop()
    incomplete["cells"] = incomplete_cells
    with pytest.raises(MapValidationError, match="complete grid coverage"):
        load_map_from_json(json.dumps(incomplete))

    duplicate_coord = _valid_2x3_payload()
    dup_cells = copy.deepcopy(duplicate_coord["cells"])
    assert isinstance(dup_cells, list)
    dup_cells[-1] = {"coord": {"x": 0, "y": 0}, "kind": "traversable"}
    duplicate_coord["cells"] = dup_cells
    with pytest.raises(MapValidationError, match="Duplicate cell coordinate"):
        load_map_from_json(json.dumps(duplicate_coord))

    bad_kind = _valid_2x3_payload()
    kind_cells = copy.deepcopy(bad_kind["cells"])
    assert isinstance(kind_cells, list)
    kind_cells[0] = {"coord": {"x": 0, "y": 0}, "kind": "wall"}
    bad_kind["cells"] = kind_cells
    with pytest.raises(MapValidationError, match=r"cells\.0\.kind"):
        load_map_from_json(json.dumps(bad_kind))


def test_obstacle_and_station_inconsistencies_and_unknown_fields_rejected() -> None:
    # Obstacle pointing at traversable cell (contradiction with cell classification).
    mismatch_obs = _valid_2x3_payload()
    mismatch_obs["static_obstacles"] = [
        {"obstacle_id": "obs-1", "position": {"x": 1, "y": 0}},
    ]
    with pytest.raises(MapValidationError, match="StaticObstacle positions"):
        load_map_from_json(json.dumps(mismatch_obs))

    # Duplicate obstacle IDs (and matching obstacle cell).
    dup_obs = _valid_2x3_payload()
    dup_obs_cells = copy.deepcopy(dup_obs["cells"])
    assert isinstance(dup_obs_cells, list)
    dup_obs_cells[1] = {"coord": {"x": 1, "y": 0}, "kind": "obstacle"}
    dup_obs["cells"] = dup_obs_cells
    dup_obs["static_obstacles"] = [
        {"obstacle_id": "obs-1", "position": {"x": 0, "y": 1}},
        {"obstacle_id": "obs-1", "position": {"x": 1, "y": 0}},
    ]
    with pytest.raises(MapValidationError, match="Duplicate ObstacleId"):
        load_map_from_json(json.dumps(dup_obs))

    # Duplicate station IDs across pickup & dropoff.
    dup_station_id = _valid_2x3_payload()
    dup_station_id["drop_off_stations"] = [
        {"station_id": "p-1", "position": {"x": 1, "y": 2}, "station_type": "dropoff"},
    ]
    with pytest.raises(MapValidationError, match="Duplicate StationId"):
        load_map_from_json(json.dumps(dup_station_id))

    # Station located on obstacle cell.
    station_on_obs = _valid_2x3_payload()
    station_on_obs["pickup_stations"] = [
        {"station_id": "p-1", "position": {"x": 0, "y": 1}, "station_type": "pickup"},
    ]
    with pytest.raises(MapValidationError, match="cannot occupy an obstacle cell"):
        load_map_from_json(json.dumps(station_on_obs))

    # Duplicate station position.
    dup_station_pos = _valid_2x3_payload()
    dup_station_pos["drop_off_stations"] = [
        {"station_id": "d-1", "position": {"x": 0, "y": 0}, "station_type": "dropoff"},
    ]
    with pytest.raises(MapValidationError, match="Duplicate station position"):
        load_map_from_json(json.dumps(dup_station_pos))

    # Invalid station type.
    bad_station_type = _valid_2x3_payload()
    bad_station_type["pickup_stations"] = [
        {"station_id": "p-1", "position": {"x": 0, "y": 0}, "station_type": "charging"},
    ]
    with pytest.raises(MapValidationError, match=r"pickup_stations\.0\.station_type"):
        load_map_from_json(json.dumps(bad_station_type))

    # Unknown top-level field & unknown redundant cell property.
    extra_top = _valid_2x3_payload()
    extra_top["unexpected_field"] = True
    with pytest.raises(MapValidationError, match="unexpected_field"):
        load_map_from_json(json.dumps(extra_top))

    extra_cell = _valid_2x3_payload()
    cells = copy.deepcopy(extra_cell["cells"])
    assert isinstance(cells, list)
    cells[0] = {"coord": {"x": 0, "y": 0}, "kind": "traversable", "is_traversable": True}
    extra_cell["cells"] = cells
    with pytest.raises(MapValidationError, match="is_traversable"):
        load_map_from_json(json.dumps(extra_cell))

    bad_obs_container = _valid_2x3_payload()
    bad_obs_container["static_obstacles"] = {"obs-1": [0, 1]}
    with pytest.raises(MapValidationError, match="static_obstacles"):
        load_map_from_json(json.dumps(bad_obs_container))

    oob_station = _valid_2x3_payload()
    oob_station["drop_off_stations"] = [
        {"station_id": "d-oob", "position": {"x": 2, "y": 0}, "station_type": "dropoff"},
    ]
    with pytest.raises(MapValidationError, match="out of bounds"):
        load_map_from_json(json.dumps(oob_station))

    blank_label = _valid_2x3_payload()
    blank_label["pickup_stations"] = [
        {
            "station_id": "p-1",
            "position": {"x": 0, "y": 0},
            "station_type": "pickup",
            "label": "   ",
        },
    ]
    with pytest.raises(MapValidationError, match="Label must not be blank"):
        load_map_from_json(json.dumps(blank_label))


def test_file_errors_missing_directory_and_invalid_encoding(tmp_path: Path) -> None:
    missing = tmp_path / "does_not_exist.json"
    with pytest.raises(MapFileError, match="not found"):
        load_map_from_file(missing)

    with pytest.raises(MapFileError, match="not a regular file"):
        load_map_from_file(tmp_path)

    bad_utf8 = tmp_path / "invalid_utf8.json"
    bad_utf8.write_bytes(b"\xff\xfe\x00\x00invalid")
    with pytest.raises(MapFileError, match="not valid UTF-8"):
        load_map_from_file(bad_utf8)

    # Confirm exception hierarchy root catches all loader failures cleanly.
    with pytest.raises(MapLoadError):
        load_map_from_file(missing)

    malformed_file = tmp_path / "broken.json"
    malformed_file.write_text('{"schema_version": 1, ', encoding="utf-8")
    loaded_bad: WarehouseMap | None = None
    with pytest.raises(MapParseError, match="Malformed warehouse map JSON"):
        loaded_bad = load_map_from_file(malformed_file)
    assert loaded_bad is None
