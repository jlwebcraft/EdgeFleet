"""Command-line interface for the EdgeFleet Phase 2 bootstrap simulator (Roadmap 2.8)."""

from __future__ import annotations

import argparse
import sys
import traceback
from collections.abc import Sequence
from pathlib import Path
from typing import TextIO

from pydantic import ValidationError

from edgefleet.domain.identifiers import ScenarioId
from edgefleet.runner import (
    BootstrapRunConfig,
    RunnerError,
    render_warehouse_to_svg,
    run_bootstrap_simulation,
    validate_map_file,
)
from edgefleet.visualization import DEFAULT_CELL_SIZE, VisualizationError


def build_parser() -> argparse.ArgumentParser:
    """Create the argument parser for ``edgefleet`` and ``python -m edgefleet``."""
    parser = argparse.ArgumentParser(
        prog="edgefleet",
        description=(
            "EdgeFleet Phase 2 deterministic bootstrap simulator CLI "
            "(no autonomous agent movement or task allocation yet)."
        ),
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Include full Python traceback on unexpected internal errors.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    run_parser = subparsers.add_parser(
        "run",
        help="Validate a map, generate a seeded scenario, and step the bootstrap simulation.",
    )
    run_parser.add_argument("--map", required=True, type=Path, help="Path to warehouse map JSON.")
    run_parser.add_argument(
        "--scenario-id",
        required=True,
        type=str,
        help="Non-empty scenario identifier.",
    )
    run_parser.add_argument(
        "--seed",
        required=True,
        type=int,
        help="Explicit non-negative integer seed for deterministic scenario generation.",
    )
    run_parser.add_argument(
        "--robots",
        required=True,
        type=int,
        help="Number of robots to initialize (non-negative integer).",
    )
    run_parser.add_argument(
        "--tasks",
        required=True,
        type=int,
        help="Number of tasks to generate (non-negative integer).",
    )
    run_parser.add_argument(
        "--ticks",
        required=True,
        type=int,
        help="Number of deterministic simulation ticks to execute (non-negative integer).",
    )
    run_parser.add_argument(
        "--no-station-spawns",
        action="store_true",
        help="Disallow spawning robots on pickup or drop-off station cells.",
    )
    run_parser.add_argument(
        "--compact",
        action="store_true",
        help="Emit single-line compact JSON output instead of pretty-printed JSON.",
    )

    validate_parser = subparsers.add_parser(
        "validate-map",
        help="Validate a warehouse map JSON file and print dimension/entity counts.",
    )
    validate_parser.add_argument(
        "--map",
        required=True,
        type=Path,
        help="Path to warehouse map JSON.",
    )
    validate_parser.add_argument(
        "--compact",
        action="store_true",
        help="Emit single-line compact JSON output instead of pretty-printed JSON.",
    )

    render_parser = subparsers.add_parser(
        "render",
        help="Render a warehouse map or deterministic bootstrap runtime snapshot to SVG.",
    )
    render_parser.add_argument(
        "--map", required=True, type=Path, help="Path to warehouse map JSON."
    )
    render_parser.add_argument("--output", required=True, type=Path, help="Output SVG file path.")
    render_parser.add_argument(
        "--scenario-id",
        default=None,
        type=str,
        help="Optional scenario ID to also initialize and render runtime robots and tasks.",
    )
    render_parser.add_argument(
        "--seed",
        default=None,
        type=int,
        help="Explicit non-negative integer seed (required when --scenario-id is supplied).",
    )
    render_parser.add_argument(
        "--robots",
        default=None,
        type=int,
        help="Number of robots to initialize (required when --scenario-id is supplied).",
    )
    render_parser.add_argument(
        "--tasks",
        default=None,
        type=int,
        help="Number of tasks to generate (required when --scenario-id is supplied).",
    )
    render_parser.add_argument(
        "--ticks",
        default=0,
        type=int,
        help="Bootstrap simulation ticks to advance before rendering (default: 0).",
    )
    render_parser.add_argument(
        "--no-station-spawns",
        action="store_true",
        help="Disallow spawning robots on pickup or drop-off station cells.",
    )
    render_parser.add_argument(
        "--cell-size",
        default=DEFAULT_CELL_SIZE,
        type=int,
        help=f"Pixel size of each square grid cell (default: {DEFAULT_CELL_SIZE}).",
    )
    render_parser.add_argument(
        "--no-create-parents",
        action="store_true",
        help="Fail instead of creating missing parent directories for --output.",
    )
    render_parser.add_argument(
        "--compact",
        action="store_true",
        help="Emit single-line compact JSON output instead of pretty-printed JSON.",
    )
    return parser


def _format_validation_error(exc: ValidationError) -> str:
    parts: list[str] = []
    for err in exc.errors():
        loc = ".".join(str(segment) for segment in err.get("loc", ())) or "input"
        parts.append(f"{loc}: {err.get('msg', 'validation error')}")
    return "; ".join(parts)


def main(
    argv: Sequence[str] | None = None,
    *,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
) -> int:
    """Run the EdgeFleet CLI and return a process exit status code."""
    out = stdout if stdout is not None else sys.stdout
    err = stderr if stderr is not None else sys.stderr
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    indent = None if getattr(args, "compact", False) else 2

    try:
        if args.command == "validate-map":
            summary = validate_map_file(args.map)
            out.write(f"{summary.to_canonical_json(indent=indent)}\n")
            return 0

        if args.command == "run":
            config = BootstrapRunConfig(
                map_path=args.map,
                scenario_id=ScenarioId(args.scenario_id),
                seed=args.seed,
                robot_count=args.robots,
                task_count=args.tasks,
                ticks=args.ticks,
                allow_station_spawns=not args.no_station_spawns,
            )
            result = run_bootstrap_simulation(config)
            out.write(f"{result.to_canonical_json(indent=indent)}\n")
            return 0

        if args.command == "render":
            render_result = render_warehouse_to_svg(
                map_path=args.map,
                output_path=args.output,
                scenario_id=args.scenario_id,
                seed=args.seed,
                robot_count=args.robots,
                task_count=args.tasks,
                ticks=args.ticks,
                allow_station_spawns=not args.no_station_spawns,
                cell_size=args.cell_size,
                create_parents=not args.no_create_parents,
            )
            out.write(f"{render_result.to_canonical_json(indent=indent)}\n")
            return 0
    except ValidationError as exc:
        err.write(f"Invalid argument value: {_format_validation_error(exc)}\n")
        return 1
    except (RunnerError, VisualizationError) as exc:
        err.write(f"Error: {exc}\n")
        return 1
    except Exception as exc:
        if args.debug:
            traceback.print_exc(file=err)
        else:
            err.write(f"Unexpected internal error: {exc}\n")
        return 1

    err.write(f"Unsupported command: {args.command}\n")
    return 2
