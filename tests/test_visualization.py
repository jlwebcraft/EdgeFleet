"""Unit tests for the deterministic 2D SVG warehouse visualizer (Roadmap 2.10)."""

from __future__ import annotations

import random
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from edgefleet.domain.geometry import GridCoord
from edgefleet.domain.identifiers import MapId, ObstacleId, RobotId, ScenarioId, StationId, TaskId
from edgefleet.domain.navigation import Path as GridPath
from edgefleet.domain.robot import RobotAvailability, RobotDefinition, RobotHealthStatus
from edgefleet.domain.task import TaskDefinition, TaskStatus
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
from edgefleet.simulation import RobotStateUpdate, RuntimeWorldSnapshot, RuntimeWorldState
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
    world.apply_state_updates(
        (RobotStateUpdate(robot_id=r2, availability=RobotAvailability.NAVIGATING),),
        updated_at_tick=2,
    )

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


def test_all_availabilities_emitted_cell_geometry_and_reordered_determinism(
    tmp_path: Path,
) -> None:
    cells = tuple(Cell(coord=GridCoord(x=x, y=y)) for y in range(3) for x in range(7))
    stations_p = (
        Station(
            station_id=StationId("p-2"),
            position=GridCoord(x=6, y=0),
            station_type=StationType.PICKUP,
        ),
        Station(
            station_id=StationId("p-1"),
            position=GridCoord(x=0, y=0),
            station_type=StationType.PICKUP,
        ),
    )
    stations_d = (
        Station(
            station_id=StationId("d-2"),
            position=GridCoord(x=6, y=2),
            station_type=StationType.DROPOFF,
        ),
        Station(
            station_id=StationId("d-1"),
            position=GridCoord(x=0, y=2),
            station_type=StationType.DROPOFF,
        ),
    )
    map_a = WarehouseMap(
        map_id=MapId("det-7x3"),
        width=7,
        height=3,
        cells=cells,
        pickup_stations=stations_p,
        drop_off_stations=stations_d,
    )
    map_b = WarehouseMap(
        map_id=MapId("det-7x3"),
        width=7,
        height=3,
        cells=tuple(reversed(cells)),
        pickup_stations=tuple(reversed(stations_p)),
        drop_off_stations=tuple(reversed(stations_d)),
    )

    all_avails = list(RobotAvailability)
    all_health = list(RobotHealthStatus)
    robot_defs = [
        RobotDefinition(
            robot_id=RobotId(f"robot-0{i + 1}"),
            initial_position=GridCoord(x=i, y=1),
        )
        for i in range(len(all_avails))
    ]
    tasks = (
        TaskDefinition(
            task_id=TaskId("task-02"),
            pickup_location=GridCoord(x=6, y=0),
            drop_off_location=GridCoord(x=6, y=2),
        ),
        TaskDefinition(
            task_id=TaskId("task-01"),
            pickup_location=GridCoord(x=0, y=0),
            drop_off_location=GridCoord(x=0, y=2),
        ),
    )

    world_a = RuntimeWorldState.from_definitions(
        warehouse_map=map_a,
        robots=robot_defs,
        tasks=tasks,
    )
    world_b = RuntimeWorldState.from_definitions(
        warehouse_map=map_b,
        robots=list(reversed(robot_defs)),
        tasks=tuple(reversed(tasks)),
    )

    world_a.assign_task(TaskId("task-01"), robot_id=RobotId("robot-02"), at_tick=0)
    world_b.assign_task(TaskId("task-01"), robot_id=RobotId("robot-02"), at_tick=0)
    prep_updates = (
        RobotStateUpdate(
            robot_id=RobotId("robot-03"),
            availability=RobotAvailability.ASSIGNED,
        ),
        RobotStateUpdate(
            robot_id=RobotId("robot-04"),
            availability=RobotAvailability.ASSIGNED,
        ),
    )
    world_a.apply_state_updates(prep_updates, updated_at_tick=0)
    world_b.apply_state_updates(tuple(reversed(prep_updates)), updated_at_tick=0)

    updates = tuple(
        RobotStateUpdate(
            robot_id=RobotId(f"robot-0{i + 1}"),
            availability=avail,
            health=all_health[i % len(all_health)],
            current_task_id=TaskId("task-01") if i == 1 else None,
        )
        for i, avail in enumerate(all_avails)
    )
    world_a.apply_state_updates(updates, updated_at_tick=1)
    world_b.apply_state_updates(tuple(reversed(updates)), updated_at_tick=1)

    random.seed(777)
    rng_before = random.getstate()
    svg_a = render_warehouse_svg(map_a, snapshot=world_a.snapshot)
    svg_b = render_warehouse_svg(map_b, snapshot=world_b.snapshot)
    assert random.getstate() == rng_before
    assert isinstance(world_a.snapshot, RuntimeWorldSnapshot)
    assert svg_a.encode("utf-8") == svg_b.encode("utf-8")
    assert str(tmp_path) not in svg_a

    # Verify non-inverted SVG cell rect placement for all 4 corners + interior cell (3, 1).
    root = ET.fromstring(svg_a)
    cell_rects = {
        el.attrib["id"]: (int(el.attrib["x"]), int(el.attrib["y"]))
        for el in root.findall(f".//{SVG_NS}g[@id='warehouse-grid']/{SVG_NS}rect")
    }
    tl = cell_rects["cell-0-0"]
    tr = cell_rects["cell-6-0"]
    bl = cell_rects["cell-0-2"]
    br = cell_rects["cell-6-2"]
    interior = cell_rects["cell-3-1"]
    assert tl[0] == bl[0] < interior[0] < tr[0] == br[0]
    assert tl[1] == tr[1] < interior[1] < bl[1] == br[1]

    # Verify every availability has a non-color text code inside its rendered robot group.
    expected_codes = {"IDL", "ASN", "NAV", "BLK", "CHG", "FAIL", "OFF"}
    robot_texts = {
        "".join(t.text or "" for t in g.findall(f"{SVG_NS}text"))
        for g in root.findall(f".//{SVG_NS}g[@id='robots']/{SVG_NS}g")
    }
    for code in expected_codes:
        assert any(code in combined for combined in robot_texts)

    # Verify invalid cell_size and empty output_path rejected without leaving files.
    for bad_size in (32, True):
        with pytest.raises(VisualizationError, match="cell_size"):
            render_warehouse_svg(map_a, cell_size=bad_size)
    with pytest.raises(VisualizationError, match="empty"):
        save_warehouse_svg("   ", map_a)
    saved = save_warehouse_svg(tmp_path / "repeat.svg", snapshot=world_a.snapshot)
    assert str(tmp_path) not in saved.read_text(encoding="utf-8")
