"""Deterministic 2D SVG warehouse grid visualizer and state exporter (Roadmap 2.10)."""

from __future__ import annotations

import os
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Final

from edgefleet.domain.geometry import GridCoord
from edgefleet.domain.robot import RobotAvailability, RobotHealthStatus, RobotState
from edgefleet.domain.warehouse import (
    CellKind,
    Station,
    StationType,
    WarehouseMap,
)
from edgefleet.simulation.world import RuntimeWorldSnapshot

DEFAULT_CELL_SIZE: Final[int] = 76
MIN_CELL_SIZE: Final[int] = 48
GRID_ORIGIN_X: Final[int] = 72
GRID_ORIGIN_Y: Final[int] = 76
SIDE_PANEL_GAP: Final[int] = 24
SIDE_PANEL_WIDTH: Final[int] = 340
RIGHT_MARGIN: Final[int] = 28
BOTTOM_MARGIN: Final[int] = 24
BASE_PANEL_HEIGHT: Final[int] = 360

_SVG_NS: Final[str] = "http://www.w3.org/2000/svg"


_AVAILABILITY_STYLE: Final[dict[RobotAvailability, tuple[str, str, str, str]]] = {
    # (short_code, stroke_color, fill_color, stroke_dasharray)
    RobotAvailability.IDLE: ("IDL", "#475569", "#f8fafc", "4,2"),
    RobotAvailability.ASSIGNED: ("ASN", "#1d4ed8", "#eff6ff", ""),
    RobotAvailability.NAVIGATING: ("NAV", "#0369a1", "#e0f2fe", ""),
    RobotAvailability.BLOCKED: ("BLK", "#b45309", "#fef3c7", "5,2"),
    RobotAvailability.CHARGING: ("CHG", "#0f766e", "#ccfbf1", "2,2"),
    RobotAvailability.FAILED: ("FAIL", "#b91c1c", "#fee2e2", ""),
    RobotAvailability.OFFLINE: ("OFF", "#64748b", "#e2e8f0", "2,3"),
}

_HEALTH_CODE: Final[dict[RobotHealthStatus, str]] = {
    RobotHealthStatus.HEALTHY: "ok",
    RobotHealthStatus.DEGRADED: "deg",
    RobotHealthStatus.LOW_BATTERY: "low",
    RobotHealthStatus.FAILED: "fail",
}


class VisualizationError(ValueError):
    """Raised when warehouse visualization inputs or output files are invalid."""


def _validate_cell_size(cell_size: int) -> int:
    if isinstance(cell_size, bool) or not isinstance(cell_size, int) or cell_size < MIN_CELL_SIZE:
        msg = f"cell_size must be an integer >= {MIN_CELL_SIZE}, got {cell_size!r}."
        raise VisualizationError(msg)
    return cell_size


def grid_cell_top_left(coord: GridCoord, *, cell_size: int = DEFAULT_CELL_SIZE) -> tuple[int, int]:
    """Return top-left SVG ``(x, y)`` pixel coordinates for ``coord`` per ADR-002."""
    validated_size = _validate_cell_size(cell_size)
    return (
        GRID_ORIGIN_X + coord.x * validated_size,
        GRID_ORIGIN_Y + coord.y * validated_size,
    )


def grid_cell_center(
    coord: GridCoord, *, cell_size: int = DEFAULT_CELL_SIZE
) -> tuple[float, float]:
    """Return center SVG ``(cx, cy)`` pixel coordinates for ``coord`` per ADR-002."""
    left, top = grid_cell_top_left(coord, cell_size=cell_size)
    return (left + cell_size / 2.0, top + cell_size / 2.0)


def _sub_el(
    parent: ET.Element,
    tag: str,
    *,
    text: str | None = None,
    **attrib: str,
) -> ET.Element:
    elem = ET.SubElement(parent, tag, attrib)
    if text is not None:
        elem.text = text
    return elem


def _add_defs(root: ET.Element) -> None:
    defs = _sub_el(root, "defs")
    pattern = _sub_el(
        defs,
        "pattern",
        id="obstacle-hatch",
        width="10",
        height="10",
        patternUnits="userSpaceOnUse",
        patternTransform="rotate(45)",
    )
    _sub_el(
        pattern,
        "line",
        x1="0",
        y1="0",
        x2="0",
        y2="10",
        stroke="#64748b",
        **{"stroke-width": "2"},
    )


def _render_station(
    group: ET.Element,
    station: Station,
    *,
    cell_size: int,
) -> None:
    cx, _cy = grid_cell_center(station.position, cell_size=cell_size)
    left, top = grid_cell_top_left(station.position, cell_size=cell_size)
    prefix = "P" if station.station_type is StationType.PICKUP else "D"
    station_el = _sub_el(
        group,
        "g",
        id=f"station-{station.station_id.root}",
        **{
            "data-station-id": station.station_id.root,
            "data-station-type": station.station_type.value,
            "data-x": str(station.position.x),
            "data-y": str(station.position.y),
        },
    )
    desc_label = f" ({station.label})" if station.label else ""
    _sub_el(
        station_el,
        "title",
        text=(
            f"{station.station_type.value.upper()} {station.station_id.root}{desc_label} "
            f"@ ({station.position.x}, {station.position.y})"
        ),
    )

    if station.station_type is StationType.PICKUP:
        pts = f"{cx:.1f},{top + 16:.1f} {cx + 12:.1f},{top + 36:.1f} {cx - 12:.1f},{top + 36:.1f}"
        _sub_el(
            station_el,
            "polygon",
            points=pts,
            fill="#dbeafe",
            stroke="#1d4ed8",
            **{"stroke-width": "1.8"},
        )
    else:
        _sub_el(
            station_el,
            "rect",
            x=f"{cx - 11:.1f}",
            y=f"{top + 16:.1f}",
            width="22",
            height="20",
            rx="2",
            fill="#dcfce7",
            stroke="#15803d",
            **{"stroke-width": "1.8"},
        )

    _sub_el(
        station_el,
        "text",
        text=f"{prefix}:{station.station_id.root}",
        x=f"{left + cell_size / 2.0:.1f}",
        y=f"{top + 12:.1f}",
        fill="#0f172a",
        **{
            "font-family": "ui-monospace, Consolas, monospace",
            "font-size": "9.5",
            "font-weight": "700",
            "text-anchor": "middle",
        },
    )


def _render_robot_paths(
    paths_group: ET.Element,
    snapshot: RuntimeWorldSnapshot,
    *,
    cell_size: int,
) -> None:
    for robot in snapshot.iter_robots():
        path = robot.current_path
        if path.is_empty:
            continue
        coords_px = [grid_cell_center(wp, cell_size=cell_size) for wp in path.waypoints]
        points_str = " ".join(f"{x:.1f},{y:.1f}" for x, y in coords_px)
        chain_str = " -> ".join(f"({wp.x},{wp.y})" for wp in path.waypoints)

        path_el = _sub_el(
            paths_group,
            "g",
            id=f"path-{robot.robot_id.root}",
            **{
                "data-robot-id": robot.robot_id.root,
                "data-waypoint-count": str(len(path.waypoints)),
                "data-total-cost": f"{path.total_cost:.2f}",
            },
        )
        _sub_el(
            path_el,
            "title",
            text=f"Path {robot.robot_id.root}: {chain_str} (cost={path.total_cost:.2f})",
        )
        _sub_el(
            path_el,
            "polyline",
            points=points_str,
            fill="none",
            stroke="#0284c7",
            **{
                "stroke-width": "3",
                "stroke-dasharray": "6,3",
                "stroke-linecap": "round",
                "stroke-linejoin": "round",
            },
        )
        for wx, wy in coords_px:
            _sub_el(
                path_el,
                "circle",
                cx=f"{wx:.1f}",
                cy=f"{wy:.1f}",
                r="3",
                fill="#0284c7",
            )
        end_x, end_y = coords_px[-1]
        _sub_el(
            path_el,
            "circle",
            cx=f"{end_x:.1f}",
            cy=f"{end_y:.1f}",
            r="6",
            fill="none",
            stroke="#0369a1",
            **{"stroke-width": "1.8"},
        )


def _render_robot(
    robots_group: ET.Element,
    robot: RobotState,
    *,
    cell_size: int,
) -> None:
    cx, cy = grid_cell_center(robot.position, cell_size=cell_size)
    left, top = grid_cell_top_left(robot.position, cell_size=cell_size)
    avail_code, stroke_col, fill_col, dash = _AVAILABILITY_STYLE[robot.availability]
    health_code = _HEALTH_CODE[robot.health]
    task_label = robot.current_task_id.root if robot.current_task_id is not None else "-"
    battery_pct = round((robot.battery_level / robot.battery_capacity) * 100.0)

    robot_el = _sub_el(
        robots_group,
        "g",
        id=f"robot-{robot.robot_id.root}",
        **{
            "data-robot-id": robot.robot_id.root,
            "data-x": str(robot.position.x),
            "data-y": str(robot.position.y),
            "data-availability": robot.availability.value,
            "data-health": robot.health.value,
            "data-battery-level": f"{robot.battery_level:.2f}",
            "data-battery-capacity": f"{robot.battery_capacity:.2f}",
            "data-task-id": task_label,
        },
    )
    _sub_el(
        robot_el,
        "title",
        text=(
            f"Robot {robot.robot_id.root} @ ({robot.position.x},{robot.position.y}) | "
            f"avail={robot.availability.value} | health={robot.health.value} | "
            f"battery={robot.battery_level:.1f}/{robot.battery_capacity:.1f} ({battery_pct}%) | "
            f"task={task_label}"
        ),
    )

    circle_attrs: dict[str, str] = {
        "cx": f"{cx:.1f}",
        "cy": f"{cy:.1f}",
        "r": "14",
        "fill": fill_col,
        "stroke": stroke_col,
        "stroke-width": "2.2",
    }
    if dash:
        circle_attrs["stroke-dasharray"] = dash
    _sub_el(robot_el, "circle", **circle_attrs)

    if robot.availability is RobotAvailability.ASSIGNED:
        _sub_el(
            robot_el,
            "circle",
            cx=f"{cx:.1f}",
            cy=f"{cy:.1f}",
            r="10.5",
            fill="none",
            stroke=stroke_col,
            **{"stroke-width": "1.2"},
        )
    elif robot.availability is RobotAvailability.FAILED:
        _sub_el(
            robot_el,
            "line",
            x1=f"{cx - 8:.1f}",
            y1=f"{cy - 8:.1f}",
            x2=f"{cx + 8:.1f}",
            y2=f"{cy + 8:.1f}",
            stroke=stroke_col,
            **{"stroke-width": "1.6"},
        )
        _sub_el(
            robot_el,
            "line",
            x1=f"{cx + 8:.1f}",
            y1=f"{cy - 8:.1f}",
            x2=f"{cx - 8:.1f}",
            y2=f"{cy + 8:.1f}",
            stroke=stroke_col,
            **{"stroke-width": "1.6"},
        )

    _sub_el(
        robot_el,
        "text",
        text=avail_code,
        x=f"{cx:.1f}",
        y=f"{cy + 3.0:.1f}",
        fill="#0f172a",
        **{
            "font-family": "ui-monospace, Consolas, monospace",
            "font-size": "8.5",
            "font-weight": "700",
            "text-anchor": "middle",
        },
    )
    _sub_el(
        robot_el,
        "text",
        text=robot.robot_id.root,
        x=f"{left + cell_size / 2.0:.1f}",
        y=f"{top + cell_size - 14:.1f}",
        fill="#0f172a",
        **{
            "font-family": "ui-monospace, Consolas, monospace",
            "font-size": "8.5",
            "font-weight": "700",
            "text-anchor": "middle",
        },
    )
    bottom_label = f"B:{battery_pct}% H:{health_code}"
    if robot.current_task_id is not None:
        bottom_label = f"{bottom_label} {robot.current_task_id.root}"
    _sub_el(
        robot_el,
        "text",
        text=bottom_label,
        x=f"{left + cell_size / 2.0:.1f}",
        y=f"{top + cell_size - 4:.1f}",
        fill="#334155",
        **{
            "font-family": "ui-monospace, Consolas, monospace",
            "font-size": "7.5",
            "text-anchor": "middle",
        },
    )


def _compute_panel_height(snapshot: RuntimeWorldSnapshot | None) -> int:
    if snapshot is None:
        return BASE_PANEL_HEIGHT
    return BASE_PANEL_HEIGHT + 120 + len(snapshot.task_states) * 16


def _render_legend_and_summary(
    panel: ET.Element,
    *,
    panel_x: int,
    panel_y: int,
    warehouse_map: WarehouseMap,
    snapshot: RuntimeWorldSnapshot | None,
) -> None:
    panel_h = _compute_panel_height(snapshot)
    _sub_el(
        panel,
        "rect",
        x=str(panel_x),
        y=str(panel_y),
        width=str(SIDE_PANEL_WIDTH),
        height=str(panel_h),
        rx="6",
        fill="#f8fafc",
        stroke="#cbd5e1",
        **{"stroke-width": "1.2"},
    )
    _sub_el(
        panel,
        "text",
        text="Warehouse Legend & State Summary",
        x=str(panel_x + 14),
        y=str(panel_y + 24),
        fill="#0f172a",
        **{
            "font-family": "system-ui, -apple-system, sans-serif",
            "font-size": "13",
            "font-weight": "700",
        },
    )

    entries: list[tuple[str, str, str, str]] = [
        ("traversable", "Traversable cell", "#ffffff", "#94a3b8"),
        ("obstacle", "Static obstacle cell", "#cbd5e1", "#334155"),
        ("pickup", "Pickup station (P: triangle)", "#dbeafe", "#1d4ed8"),
        ("dropoff", "Drop-off station (D: square)", "#dcfce7", "#15803d"),
        ("path", "Planned Path (4-connected waypoints)", "#0284c7", "#0284c7"),
    ]
    row_y = panel_y + 42
    for kind, label, fill_col, stroke_col in entries:
        if kind == "pickup":
            pts = (
                f"{panel_x + 22},{row_y + 2} "
                f"{panel_x + 30},{row_y + 14} "
                f"{panel_x + 14},{row_y + 14}"
            )
            _sub_el(
                panel,
                "polygon",
                points=pts,
                fill=fill_col,
                stroke=stroke_col,
                **{"stroke-width": "1.5"},
            )
        elif kind == "path":
            _sub_el(
                panel,
                "line",
                x1=str(panel_x + 14),
                y1=str(row_y + 9),
                x2=str(panel_x + 30),
                y2=str(row_y + 9),
                stroke=stroke_col,
                **{"stroke-width": "2.6", "stroke-dasharray": "4,2"},
            )
        else:
            _sub_el(
                panel,
                "rect",
                x=str(panel_x + 14),
                y=str(row_y + 2),
                width="16",
                height="14",
                fill=fill_col,
                stroke=stroke_col,
                **{"stroke-width": "1.5"},
            )
        _sub_el(
            panel,
            "text",
            text=label,
            x=str(panel_x + 40),
            y=str(row_y + 13),
            fill="#1e293b",
            **{"font-family": "system-ui, -apple-system, sans-serif", "font-size": "11"},
        )
        row_y += 22

    traversable_count = sum(1 for cell in warehouse_map.cells if cell.is_traversable)
    summary_lines = [
        f"Map ID: {warehouse_map.map_id.root}",
        f"Dimensions: {warehouse_map.width} x {warehouse_map.height} "
        f"({len(warehouse_map.cells)} cells)",
        f"Traversable / Obstacles: {traversable_count} / {len(warehouse_map.static_obstacles)}",
        f"Pickup / Drop-off stations: {len(warehouse_map.pickup_stations)} / "
        f"{len(warehouse_map.drop_off_stations)}",
        "Coordinates: (0,0) top-left; x->East, y->South",
        "Avail: IDL ASN NAV BLK CHG FAIL OFF",
        "Health: ok | deg | low | fail",
    ]
    info_y = row_y + 14
    for line in summary_lines:
        _sub_el(
            panel,
            "text",
            text=line,
            x=str(panel_x + 14),
            y=str(info_y),
            fill="#334155",
            **{"font-family": "ui-monospace, Consolas, monospace", "font-size": "9.5"},
        )
        info_y += 17

    if snapshot is not None:
        info_y += 8
        _sub_el(
            panel,
            "text",
            text=(
                f"Runtime Tick {snapshot.sim_tick} | "
                f"Robots: {len(snapshot.robots)} | Tasks: {len(snapshot.task_states)}"
            ),
            x=str(panel_x + 14),
            y=str(info_y),
            fill="#0f172a",
            **{
                "font-family": "system-ui, -apple-system, sans-serif",
                "font-size": "11.5",
                "font-weight": "700",
            },
        )
        info_y += 16
        _sub_el(
            panel,
            "text",
            text="Snapshot view only (no fake routing/collision claim)",
            x=str(panel_x + 14),
            y=str(info_y),
            fill="#64748b",
            **{"font-family": "ui-monospace, Consolas, monospace", "font-size": "9"},
        )
        info_y += 18

        tasks_group = _sub_el(panel, "g", id="task-summary")
        if not snapshot.task_states:
            _sub_el(
                tasks_group,
                "text",
                text="(no tasks in scenario)",
                x=str(panel_x + 14),
                y=str(info_y),
                fill="#64748b",
                **{"font-family": "ui-monospace, Consolas, monospace", "font-size": "9.5"},
            )
        else:
            for task in snapshot.iter_tasks():
                owner = task.assigned_robot_id.root if task.assigned_robot_id is not None else "-"
                _sub_el(
                    tasks_group,
                    "text",
                    text=f"{task.task_id.root} | {task.status.value} | {owner}",
                    x=str(panel_x + 14),
                    y=str(info_y),
                    fill="#1e293b",
                    **{
                        "font-family": "ui-monospace, Consolas, monospace",
                        "font-size": "9.5",
                        "data-task-id": task.task_id.root,
                        "data-status": task.status.value,
                        "data-assigned-robot": owner,
                    },
                )
                info_y += 16


def _resolve_render_inputs(
    warehouse_map: WarehouseMap | None,
    snapshot: RuntimeWorldSnapshot | None,
) -> WarehouseMap:
    if warehouse_map is None and snapshot is None:
        msg = "Either warehouse_map or snapshot must be provided for SVG rendering."
        raise VisualizationError(msg)
    if (
        warehouse_map is not None
        and snapshot is not None
        and snapshot.warehouse_map != warehouse_map
    ):
        msg = (
            f"warehouse_map '{warehouse_map.map_id}' does not match "
            f"snapshot.warehouse_map '{snapshot.warehouse_map.map_id}'."
        )
        raise VisualizationError(msg)
    return warehouse_map if warehouse_map is not None else snapshot.warehouse_map  # type: ignore[union-attr]


def render_warehouse_svg(
    warehouse_map: WarehouseMap | None = None,
    *,
    snapshot: RuntimeWorldSnapshot | None = None,
    cell_size: int = DEFAULT_CELL_SIZE,
) -> str:
    """Render a deterministic, standards-compliant 2D SVG view of a map or runtime snapshot."""
    resolved_map = _resolve_render_inputs(warehouse_map, snapshot)
    validated_size = _validate_cell_size(cell_size)

    grid_w = resolved_map.width * validated_size
    grid_h = resolved_map.height * validated_size
    panel_x = GRID_ORIGIN_X + grid_w + SIDE_PANEL_GAP
    panel_h = _compute_panel_height(snapshot)
    svg_w = panel_x + SIDE_PANEL_WIDTH + RIGHT_MARGIN
    svg_h = max(
        GRID_ORIGIN_Y + grid_h + BOTTOM_MARGIN,
        GRID_ORIGIN_Y + panel_h + BOTTOM_MARGIN,
    )

    root_attrib: dict[str, str] = {
        "xmlns": _SVG_NS,
        "version": "1.1",
        "width": str(svg_w),
        "height": str(svg_h),
        "viewBox": f"0 0 {svg_w} {svg_h}",
        "data-map-id": resolved_map.map_id.root,
        "data-map-width": str(resolved_map.width),
        "data-map-height": str(resolved_map.height),
    }
    if snapshot is not None:
        root_attrib["data-sim-tick"] = str(snapshot.sim_tick)
        root_attrib["data-robot-count"] = str(len(snapshot.robots))
        root_attrib["data-task-count"] = str(len(snapshot.task_states))

    root = ET.Element("svg", attrib=root_attrib)
    _sub_el(
        root,
        "title",
        text=f"EdgeFleet Warehouse {resolved_map.map_id.root} "
        f"({resolved_map.width}x{resolved_map.height})",
    )
    runtime_desc = (
        f" Runtime tick={snapshot.sim_tick}, robots={len(snapshot.robots)}, "
        f"tasks={len(snapshot.task_states)}."
        if snapshot is not None
        else " Static warehouse layout."
    )
    _sub_el(
        root,
        "desc",
        text=(
            f"2D grid representation of warehouse {resolved_map.map_id.root} "
            f"with ADR-002 top-left (0,0) coordinates, {len(resolved_map.static_obstacles)} "
            f"obstacles, {len(resolved_map.pickup_stations)} pickup stations, and "
            f"{len(resolved_map.drop_off_stations)} drop-off stations.{runtime_desc}"
        ),
    )
    _add_defs(root)

    _sub_el(
        root,
        "rect",
        x="0",
        y="0",
        width=str(svg_w),
        height=str(svg_h),
        fill="#ffffff",
    )

    header = _sub_el(root, "g", id="header")
    _sub_el(
        header,
        "text",
        text=f"EdgeFleet Warehouse Debug View — {resolved_map.map_id.root}",
        x=str(GRID_ORIGIN_X),
        y="28",
        fill="#0f172a",
        **{
            "font-family": "system-ui, -apple-system, sans-serif",
            "font-size": "16",
            "font-weight": "700",
        },
    )
    header_sub = (
        (
            f"Grid {resolved_map.width}x{resolved_map.height} | "
            f"tick={snapshot.sim_tick} | robots={len(snapshot.robots)} | "
            f"tasks={len(snapshot.task_states)} | ADR-002 origin (0,0) top-left"
        )
        if snapshot is not None
        else (
            f"Grid {resolved_map.width}x{resolved_map.height} | "
            "Static warehouse map | ADR-002 origin (0,0) top-left"
        )
    )
    _sub_el(
        header,
        "text",
        text=header_sub,
        x=str(GRID_ORIGIN_X),
        y="46",
        fill="#475569",
        **{"font-family": "ui-monospace, Consolas, monospace", "font-size": "11"},
    )

    axes = _sub_el(root, "g", id="axes")
    for x in range(resolved_map.width):
        col_x = GRID_ORIGIN_X + x * validated_size + validated_size / 2.0
        _sub_el(
            axes,
            "text",
            text=str(x),
            x=f"{col_x:.1f}",
            y=str(GRID_ORIGIN_Y - 10),
            fill="#475569",
            **{
                "font-family": "ui-monospace, Consolas, monospace",
                "font-size": "11",
                "text-anchor": "middle",
            },
        )
    for y in range(resolved_map.height):
        row_y = GRID_ORIGIN_Y + y * validated_size + validated_size / 2.0 + 4.0
        _sub_el(
            axes,
            "text",
            text=str(y),
            x=str(GRID_ORIGIN_X - 14),
            y=f"{row_y:.1f}",
            fill="#475569",
            **{
                "font-family": "ui-monospace, Consolas, monospace",
                "font-size": "11",
                "text-anchor": "end",
            },
        )

    grid_group = _sub_el(root, "g", id="warehouse-grid")
    ordered_cells = sorted(resolved_map.cells, key=lambda c: (c.coord.y, c.coord.x))
    for cell in ordered_cells:
        left, top = grid_cell_top_left(cell.coord, cell_size=validated_size)
        is_obs = cell.kind is CellKind.OBSTACLE
        _sub_el(
            grid_group,
            "rect",
            id=f"cell-{cell.coord.x}-{cell.coord.y}",
            x=str(left),
            y=str(top),
            width=str(validated_size),
            height=str(validated_size),
            fill="#e2e8f0" if is_obs else "#ffffff",
            stroke="#cbd5e1",
            **{
                "stroke-width": "1",
                "data-x": str(cell.coord.x),
                "data-y": str(cell.coord.y),
                "data-kind": cell.kind.value,
            },
        )

    obstacles_group = _sub_el(root, "g", id="static-obstacles")
    ordered_obstacles = sorted(
        resolved_map.static_obstacles,
        key=lambda o: (o.position.y, o.position.x, o.obstacle_id),
    )
    for obstacle in ordered_obstacles:
        left, top = grid_cell_top_left(obstacle.position, cell_size=validated_size)
        pad = 4
        obs_el = _sub_el(
            obstacles_group,
            "g",
            id=f"obstacle-{obstacle.obstacle_id.root}",
            **{
                "data-obstacle-id": obstacle.obstacle_id.root,
                "data-x": str(obstacle.position.x),
                "data-y": str(obstacle.position.y),
            },
        )
        obs_desc = f" ({obstacle.label})" if obstacle.label else ""
        _sub_el(
            obs_el,
            "title",
            text=(
                f"Static obstacle {obstacle.obstacle_id.root}{obs_desc} "
                f"@ ({obstacle.position.x}, {obstacle.position.y})"
            ),
        )
        _sub_el(
            obs_el,
            "rect",
            x=str(left + pad),
            y=str(top + pad),
            width=str(validated_size - 2 * pad),
            height=str(validated_size - 2 * pad),
            rx="3",
            fill="url(#obstacle-hatch)",
            stroke="#334155",
            **{"stroke-width": "1.6"},
        )
        _sub_el(
            obs_el,
            "text",
            text=obstacle.obstacle_id.root,
            x=f"{left + validated_size / 2.0:.1f}",
            y=f"{top + validated_size / 2.0 + 4.0:.1f}",
            fill="#0f172a",
            **{
                "font-family": "ui-monospace, Consolas, monospace",
                "font-size": "9.5",
                "font-weight": "700",
                "text-anchor": "middle",
            },
        )

    stations_group = _sub_el(root, "g", id="stations")
    ordered_stations = [
        *sorted(resolved_map.pickup_stations, key=lambda s: s.station_id),
        *sorted(resolved_map.drop_off_stations, key=lambda s: s.station_id),
    ]
    for station in ordered_stations:
        _render_station(stations_group, station, cell_size=validated_size)

    if snapshot is not None:
        paths_group = _sub_el(root, "g", id="robot-paths")
        _render_robot_paths(paths_group, snapshot, cell_size=validated_size)

        robots_group = _sub_el(root, "g", id="robots")
        for robot in snapshot.iter_robots():
            _render_robot(robots_group, robot, cell_size=validated_size)

    panel_group = _sub_el(root, "g", id="legend-and-summary")
    _render_legend_and_summary(
        panel_group,
        panel_x=panel_x,
        panel_y=GRID_ORIGIN_Y,
        warehouse_map=resolved_map,
        snapshot=snapshot,
    )

    ET.indent(root, space="  ")
    svg_body = ET.tostring(root, encoding="unicode")
    return f'<?xml version="1.0" encoding="UTF-8"?>\n{svg_body}\n'


def save_warehouse_svg(
    output_path: str | os.PathLike[str],
    warehouse_map: WarehouseMap | None = None,
    *,
    snapshot: RuntimeWorldSnapshot | None = None,
    cell_size: int = DEFAULT_CELL_SIZE,
    create_parents: bool = True,
) -> Path:
    """Render map/snapshot to SVG and atomically write UTF-8 bytes to ``output_path``."""
    raw_str = os.fspath(output_path)
    if not raw_str.strip():
        msg = "output_path must not be empty."
        raise VisualizationError(msg)

    target = Path(raw_str)
    if target.exists() and target.is_dir():
        msg = f"output_path '{target}' is an existing directory."
        raise VisualizationError(msg)

    svg_text = render_warehouse_svg(
        warehouse_map,
        snapshot=snapshot,
        cell_size=cell_size,
    )

    parent = target.parent
    try:
        if create_parents:
            parent.mkdir(parents=True, exist_ok=True)
        elif not parent.is_dir():
            msg = f"Parent directory does not exist for output_path '{target}'."
            raise VisualizationError(msg)
    except OSError as exc:
        msg = f"Cannot prepare directory for output_path '{target}': {exc}"
        raise VisualizationError(msg) from exc

    temp_path: Path | None = None
    try:
        fd, tmp_name = tempfile.mkstemp(
            prefix=".edgefleet-svg-",
            suffix=".tmp",
            dir=str(parent),
        )
        temp_path = Path(tmp_name)
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(svg_text)
        os.replace(temp_path, target)
    except OSError as exc:
        if temp_path is not None and temp_path.exists():
            temp_path.unlink(missing_ok=True)
        msg = f"Failed to write SVG to '{target}': {exc}"
        raise VisualizationError(msg) from exc

    return target
