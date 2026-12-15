"""Unit tests for the EdgeFleet CLI parser and entry points."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import sysconfig
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from edgefleet.cli import main

EXAMPLE_MAP = "examples/maps/warehouse_5x4.json"


def test_cli_run_and_validate_map_succeed() -> None:
    out = io.StringIO()
    err = io.StringIO()
    rc = main(
        [
            "validate-map",
            "--map",
            EXAMPLE_MAP,
        ],
        stdout=out,
        stderr=err,
    )
    assert rc == 0
    assert err.getvalue() == ""
    map_data = json.loads(out.getvalue())
    assert map_data["status"] == "valid"
    assert map_data["width"] == 5
    assert map_data["height"] == 4

    run_out = io.StringIO()
    run_err = io.StringIO()
    run_rc = main(
        [
            "run",
            "--map",
            EXAMPLE_MAP,
            "--scenario-id",
            "cli-demo",
            "--seed",
            "42",
            "--robots",
            "3",
            "--tasks",
            "4",
            "--ticks",
            "10",
            "--compact",
        ],
        stdout=run_out,
        stderr=run_err,
    )
    assert run_rc == 0
    assert run_err.getvalue() == ""
    run_data = json.loads(run_out.getvalue())
    assert run_data["execution_mode"] == "bootstrap_phase2"
    assert run_data["completed_steps"] == 10
    assert run_data["final_tick"] == 10
    assert run_data["robot_count"] == 3
    assert run_data["task_count"] == 4


def test_cli_rejects_invalid_inputs_cleanly(tmp_path: Path) -> None:
    # Missing required arguments triggers argparse SystemExit(2).
    with pytest.raises(SystemExit) as missing_exc:
        main(["run", "--map", EXAMPLE_MAP])
    assert missing_exc.value.code == 2

    # Negative seed, negative count, blank scenario-id, missing map return exit code 1 cleanly.
    for bad_args in (
        [
            "run",
            "--map",
            EXAMPLE_MAP,
            "--scenario-id",
            "bad-seed",
            "--seed",
            "-1",
            "--robots",
            "1",
            "--tasks",
            "1",
            "--ticks",
            "1",
        ],
        [
            "run",
            "--map",
            EXAMPLE_MAP,
            "--scenario-id",
            "bad-ticks",
            "--seed",
            "1",
            "--robots",
            "1",
            "--tasks",
            "1",
            "--ticks",
            "-2",
        ],
        [
            "run",
            "--map",
            EXAMPLE_MAP,
            "--scenario-id",
            "   ",
            "--seed",
            "1",
            "--robots",
            "1",
            "--tasks",
            "1",
            "--ticks",
            "1",
        ],
        [
            "validate-map",
            "--map",
            str(tmp_path / "missing.json"),
        ],
    ):
        out = io.StringIO()
        err = io.StringIO()
        rc = main(bad_args, stdout=out, stderr=err)
        assert rc == 1
        assert out.getvalue() == ""
        assert err.getvalue()
        assert "Traceback" not in err.getvalue()


def _installed_cli_executable() -> Path:
    script_name = "edgefleet.exe" if os.name == "nt" else "edgefleet"
    scripts_dir = sysconfig.get_path("scripts")
    assert scripts_dir, "sysconfig.get_path('scripts') returned an empty path"
    candidate = Path(scripts_dir) / script_name
    assert candidate.exists(), f"Expected installed CLI script at {candidate}"
    return candidate


def test_subprocess_module_and_installed_script_entry_points(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parents[1]

    # python -m edgefleet --help
    help_proc = subprocess.run(
        [sys.executable, "-m", "edgefleet", "--help"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    assert help_proc.returncode == 0
    assert "bootstrap simulator CLI" in help_proc.stdout

    # python -m edgefleet run (twice -> identical deterministic JSON)
    run_cmd = [
        sys.executable,
        "-m",
        "edgefleet",
        "run",
        "--map",
        EXAMPLE_MAP,
        "--scenario-id",
        "e2e-demo",
        "--seed",
        "42",
        "--robots",
        "3",
        "--tasks",
        "4",
        "--ticks",
        "10",
    ]
    run1 = subprocess.run(run_cmd, cwd=repo_root, capture_output=True, text=True, check=False)
    run2 = subprocess.run(run_cmd, cwd=repo_root, capture_output=True, text=True, check=False)
    assert run1.returncode == 0, run1.stderr
    assert run2.returncode == 0, run2.stderr
    assert run1.stdout == run2.stdout
    payload = json.loads(run1.stdout)
    assert payload["completed_steps"] == 10
    assert payload["final_tick"] == 10
    assert payload["emitted_event_count"] == 0

    # Installed console script `edgefleet` / `edgefleet.exe`
    script_exe = _installed_cli_executable()
    script_proc = subprocess.run(
        [
            str(script_exe),
            "run",
            "--map",
            EXAMPLE_MAP,
            "--scenario-id",
            "e2e-demo",
            "--seed",
            "42",
            "--robots",
            "3",
            "--tasks",
            "4",
            "--ticks",
            "10",
        ],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    assert script_proc.returncode == 0, script_proc.stderr
    assert script_proc.stdout == run1.stdout

    # Malformed map JSON rejected cleanly via installed script with exit code 1
    bad_map = tmp_path / "broken_map.json"
    bad_map.write_text("{not valid json", encoding="utf-8")
    bad_proc = subprocess.run(
        [str(script_exe), "validate-map", "--map", str(bad_map)],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    assert bad_proc.returncode == 1
    assert "Traceback" not in bad_proc.stderr
    assert "Malformed warehouse map JSON" in bad_proc.stderr

    # `--no-station-spawns` restricts spawns away from stations; excess robots exit 1.
    no_st_out = io.StringIO()
    no_st_err = io.StringIO()
    no_st_rc = main(
        [
            "run",
            "--map",
            EXAMPLE_MAP,
            "--scenario-id",
            "no-stations",
            "--seed",
            "7",
            "--robots",
            "4",
            "--tasks",
            "2",
            "--ticks",
            "2",
            "--no-station-spawns",
            "--compact",
        ],
        stdout=no_st_out,
        stderr=no_st_err,
    )
    assert no_st_rc == 0
    no_st_data = json.loads(no_st_out.getvalue())
    station_coords = {(0, 0), (0, 3), (4, 0), (4, 3)}
    for r in no_st_data["robots"]:
        assert (r["position"]["x"], r["position"]["y"]) not in station_coords

    cap_out = io.StringIO()
    cap_err = io.StringIO()
    cap_rc = main(
        [
            "run",
            "--map",
            EXAMPLE_MAP,
            "--scenario-id",
            "too-many",
            "--seed",
            "7",
            "--robots",
            "99",
            "--tasks",
            "1",
            "--ticks",
            "1",
        ],
        stdout=cap_out,
        stderr=cap_err,
    )
    assert cap_rc == 1
    assert cap_out.getvalue() == ""
    assert "eligible spawn" in cap_err.getvalue()
    assert "Traceback" not in cap_err.getvalue()


def test_cli_render_static_and_bootstrap_snapshot_outputs(tmp_path: Path) -> None:
    # Static warehouse SVG export via CLI
    static_svg = tmp_path / "static_5x4.svg"
    out_s = io.StringIO()
    err_s = io.StringIO()
    rc_s = main(
        [
            "render",
            "--map",
            EXAMPLE_MAP,
            "--output",
            str(static_svg),
            "--compact",
        ],
        stdout=out_s,
        stderr=err_s,
    )
    assert rc_s == 0, err_s.getvalue()
    summary_s = json.loads(out_s.getvalue())
    assert summary_s["status"] == "rendered"
    assert summary_s["mode"] == "static_map"
    assert summary_s["autonomous_agents_active"] is False
    assert summary_s["map_width"] == 5
    assert summary_s["map_height"] == 4
    root_s = ET.fromstring(static_svg.read_text(encoding="utf-8"))
    assert root_s.attrib["data-map-id"] == "demo-warehouse-5x4"

    # Bootstrap scenario SVG export twice -> byte-identical SVG files
    svg_a = tmp_path / "nested" / "boot_a.svg"
    svg_b = tmp_path / "nested" / "boot_b.svg"
    for target in (svg_a, svg_b):
        out_b = io.StringIO()
        err_b = io.StringIO()
        rc_b = main(
            [
                "render",
                "--map",
                EXAMPLE_MAP,
                "--output",
                str(target),
                "--scenario-id",
                "demo-visual",
                "--seed",
                "42",
                "--robots",
                "3",
                "--tasks",
                "4",
                "--ticks",
                "2",
            ],
            stdout=out_b,
            stderr=err_b,
        )
        assert rc_b == 0, err_b.getvalue()
        summary_b = json.loads(out_b.getvalue())
        assert summary_b["mode"] == "bootstrap_snapshot"
        assert summary_b["autonomous_agents_active"] is False
        assert summary_b["sim_tick"] == 2
        assert summary_b["robot_count"] == 3
        assert summary_b["task_count"] == 4

    assert svg_a.read_bytes() == svg_b.read_bytes()
    parsed_b = ET.fromstring(svg_a.read_text(encoding="utf-8"))
    assert parsed_b.attrib["data-robot-count"] == "3"
    assert parsed_b.attrib["data-task-count"] == "4"

    # Partial scenario flags, missing map, and invalid output directory fail cleanly.
    for bad_render_args in (
        ["render", "--map", EXAMPLE_MAP, "--output", str(tmp_path / "bad.svg"), "--seed", "42"],
        ["render", "--map", str(tmp_path / "missing.json"), "--output", str(tmp_path / "m.svg")],
        ["render", "--map", EXAMPLE_MAP, "--output", str(tmp_path)],
        [
            "render",
            "--map",
            EXAMPLE_MAP,
            "--output",
            str(tmp_path / "no_dir" / "x.svg"),
            "--no-create-parents",
        ],
    ):
        bad_out = io.StringIO()
        bad_err = io.StringIO()
        bad_rc = main(bad_render_args, stdout=bad_out, stderr=bad_err)
        assert bad_rc == 1
        assert bad_out.getvalue() == ""
        assert "Traceback" not in bad_err.getvalue()
