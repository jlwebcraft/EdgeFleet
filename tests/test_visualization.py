"""Unit tests for the deterministic 2D SVG warehouse visualizer (Roadmap 2.10)."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from edgefleet.domain.geometry import GridCoord
from edgefleet.domain.identifiers import MapId, ObstacleId, StationId
from edgefleet.domain.warehouse import (
    Cell,
    CellKind,
    StaticObstacle,
    Station,
    StationType,
    WarehouseMap,
)
from edgefleet.maps import load_map_from_file
from edgefleet.visualization import (
    VisualizationError,
    grid_cell_center,
    grid_cell_top_left,
    render_warehouse_svg,
    save_warehouse_svg,
)

EXAMPLE_MAP_PATH = Path("examples/maps/warehouse_5x4.json")
SVG_NS = "{http://www.w3.org/2000/svg}"


def test_render_example_5x4_map_svg_structure_and_coordinates() -> None:
    warehouse = load_map_from_file(EXAMPLE_MAP_PATH)
    before_dump = warehouse.model_dump()
    svg_text = render_warehouse_svg(warehouse)
    assert warehouse.model_dump() == before_dump

    root = ET.fromstring(svg_text)
    assert root.tag == f"{SVG_NS}svg"
    assert root.attrib["data-map-id"] == "demo-warehouse-5x4"
    assert root.attrib["data-map-width"] == "5"
    assert root.attrib["data-map-height"] == "4"
    assert "viewBox" in root.attrib

    cells = root.findall(f".//{SVG_NS}g[@id='warehouse-grid']/{SVG_NS}rect")
    assert len(cells) == 20
    assert {c.attrib["id"] for c in cells} == {f"cell-{x}-{y}" for x in range(5) for y in range(4)}

    obstacles = root.findall(f".//{SVG_NS}g[@id='static-obstacles']/{SVG_NS}g")
    assert {o.attrib["data-obstacle-id"] for o in obstacles} == {"obs-rack-1", "obs-rack-2"}

    # Verify ADR-002 non-inverted top-left origin coordinate mapping across corners + interior.
    assert grid_cell_top_left(GridCoord(x=0, y=0)) < grid_cell_top_left(GridCoord(x=4, y=0))
    tl_x, tl_y = grid_cell_center(GridCoord(x=0, y=0))
    tr_x, tr_y = grid_cell_center(GridCoord(x=4, y=0))
    bl_x, bl_y = grid_cell_center(GridCoord(x=0, y=3))
    br_x, br_y = grid_cell_center(GridCoord(x=4, y=3))
    mid_x, mid_y = grid_cell_center(GridCoord(x=2, y=1))

    assert tr_x > mid_x > tl_x
    assert tl_y == tr_y < mid_y < bl_y == br_y
    assert bl_x == tl_x < br_x == tr_x


def test_render_xml_escaping_and_atomic_file_saving(tmp_path: Path) -> None:
    cells = tuple(
        Cell(
            coord=GridCoord(x=x, y=y),
            kind=CellKind.OBSTACLE if (x, y) == (1, 1) else CellKind.TRAVERSABLE,
        )
        for y in range(3)
        for x in range(7)
    )
    special_map = WarehouseMap(
        map_id=MapId("map-7x3"),
        width=7,
        height=3,
        cells=cells,
        static_obstacles=(
            StaticObstacle(
                obstacle_id=ObstacleId("obs-1"),
                position=GridCoord(x=1, y=1),
                label='Rack <A> & "B"',
            ),
        ),
        pickup_stations=(
            Station(
                station_id=StationId("p&1"),
                position=GridCoord(x=0, y=0),
                station_type=StationType.PICKUP,
                label="In <North>",
            ),
        ),
        drop_off_stations=(
            Station(
                station_id=StationId("d-1"),
                position=GridCoord(x=6, y=2),
                station_type=StationType.DROPOFF,
            ),
        ),
    )

    svg_a = render_warehouse_svg(special_map)
    svg_b = render_warehouse_svg(special_map)
    assert svg_a == svg_b
    parsed = ET.fromstring(svg_a)
    assert parsed.tag == f"{SVG_NS}svg"

    out_file = tmp_path / "nested" / "warehouse_7x3.svg"
    written_path = save_warehouse_svg(out_file, special_map)
    assert written_path == out_file
    assert out_file.read_text(encoding="utf-8") == svg_a

    # Missing parent when create_parents=False and directory target fail cleanly.
    with pytest.raises(VisualizationError, match="Parent directory"):
        save_warehouse_svg(tmp_path / "missing_dir" / "out.svg", special_map, create_parents=False)
    with pytest.raises(VisualizationError, match="existing directory"):
        save_warehouse_svg(tmp_path, special_map)
