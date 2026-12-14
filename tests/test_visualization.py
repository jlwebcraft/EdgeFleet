"""Unit tests for the deterministic 2D SVG warehouse visualizer (Roadmap 2.10)."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from edgefleet.domain.geometry import GridCoord
from edgefleet.domain.identifiers import MapId, ObstacleId, RobotId, ScenarioId, StationId, TaskId
from edgefleet.domain.navigation import Path as GridPath
from edgefleet.domain.robot import RobotAvailability, RobotHealthStatus
from edgefleet.domain.task import TaskStatus
from edgefleet.domain.warehouse import (
    Cell,
    CellKind,
    StaticObstacle,
    Station,
    StationType,
    WarehouseMap,
)
from edgefleet.maps import load_map_from_file
from edgefleet.scenarios import ScenarioConfig, generate_scenario
from edgefleet.simulation import RobotStateUpdate, RuntimeWorldState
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


def test_render_runtime_snapshot_robots_paths_and_task_summary(tmp_path: Path) -> None:
    warehouse = load_map_from_file(EXAMPLE_MAP_PATH)
    scenario = generate_scenario(
        warehouse,
        ScenarioConfig(scenario_id=ScenarioId("viz-runtime"), seed=42, robot_count=3, task_count=3),
    )
    world = RuntimeWorldState.from_scenario(scenario)
    r1, r2, r3 = RobotId("robot-01"), RobotId("robot-02"), RobotId("robot-03")
    t1, t2 = TaskId("task-01"), TaskId("task-02")

    world.assign_task(t1, robot_id=r1, at_tick=0)
    world.transition_task(t1, target_status=TaskStatus.ACCEPTED, at_tick=1)
    world.transition_task(t1, target_status=TaskStatus.IN_PROGRESS, at_tick=2)
    world.assign_task(t2, robot_id=r2, at_tick=2)

    p1 = GridPath(
        waypoints=(
            world.get_robot(r1).position,
            GridCoord(x=3, y=1),
            GridCoord(x=4, y=1),
        ),
        total_cost=2.0,
    )
    world.apply_state_updates(
        (
            RobotStateUpdate(
                robot_id=r1,
                current_path=p1,
                battery_level=65.0,
                health=RobotHealthStatus.LOW_BATTERY,
            ),
            RobotStateUpdate(
                robot_id=r2,
                availability=RobotAvailability.CHARGING,
                battery_level=30.0,
                health=RobotHealthStatus.DEGRADED,
            ),
            RobotStateUpdate(
                robot_id=r3,
                availability=RobotAvailability.FAILED,
                battery_level=0.0,
                health=RobotHealthStatus.FAILED,
            ),
        ),
        updated_at_tick=3,
    )

    snap_before = world.snapshot.model_dump()
    svg_text = render_warehouse_svg(snapshot=world.snapshot)
    assert world.snapshot.model_dump() == snap_before

    root = ET.fromstring(svg_text)
    assert root.attrib["data-sim-tick"] == "0"
    assert root.attrib["data-robot-count"] == "3"
    assert root.attrib["data-task-count"] == "3"

    # Paths must be rendered before robots in XML document order, and empty paths skipped.
    group_ids = [el.attrib["id"] for el in root if el.tag == f"{SVG_NS}g" and "id" in el.attrib]
    assert group_ids.index("robot-paths") < group_ids.index("robots")

    polylines = root.findall(f".//{SVG_NS}g[@id='robot-paths']/{SVG_NS}g")
    assert len(polylines) == 1
    assert polylines[0].attrib["id"] == "path-robot-01"
    polyline = polylines[0].find(f"{SVG_NS}polyline")
    assert polyline is not None
    expected_points = " ".join(
        f"{x:.1f},{y:.1f}" for x, y in (grid_cell_center(wp) for wp in p1.waypoints)
    )
    assert polyline.attrib["points"] == expected_points

    robot_nodes = root.findall(f".//{SVG_NS}g[@id='robots']/{SVG_NS}g")
    assert [n.attrib["data-robot-id"] for n in robot_nodes] == ["robot-01", "robot-02", "robot-03"]
    assert robot_nodes[0].attrib["data-availability"] == "navigating"
    assert robot_nodes[0].attrib["data-health"] == "low_battery"
    assert robot_nodes[0].attrib["data-task-id"] == "task-01"
    assert robot_nodes[1].attrib["data-availability"] == "charging"
    assert robot_nodes[2].attrib["data-availability"] == "failed"

    task_rows = root.findall(f".//{SVG_NS}g[@id='task-summary']/{SVG_NS}text")
    assert [(r.attrib["data-task-id"], r.attrib["data-status"]) for r in task_rows] == [
        ("task-01", "in_progress"),
        ("task-02", "assigned"),
        ("task-03", "created"),
    ]

    # Map/snapshot mismatch rejected.
    other_map = WarehouseMap(
        map_id=MapId("other-2x2"),
        width=2,
        height=2,
        cells=tuple(Cell(coord=GridCoord(x=x, y=y)) for y in range(2) for x in range(2)),
    )
    with pytest.raises(VisualizationError, match="does not match"):
        render_warehouse_svg(other_map, snapshot=world.snapshot)
    with pytest.raises(VisualizationError, match="Either warehouse_map or snapshot"):
        render_warehouse_svg()

    out_path = save_warehouse_svg(tmp_path / "runtime.svg", snapshot=world.snapshot)
    assert out_path.read_text(encoding="utf-8") == svg_text
