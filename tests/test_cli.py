"""Unit tests for the EdgeFleet CLI parser and entry points."""

from __future__ import annotations

import io
import json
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
