"""Executor tests: the full program -> STEP -> report -> grading loop.

Each successful case pays a ~4 s child-process startup (CadQuery import), so the
suite keeps the number of subprocess cases deliberately small and covers the
remaining behaviour through static checks.
"""

import json
from pathlib import Path

import pytest

from cadkit.executor import (
    EXECUTION_FILENAME,
    PROGRAM_FILENAME,
    REPORT_FILENAME,
    RUNNER_RESULT_FILENAME,
    STEP_FILENAME,
    execute_program,
    spec_from_task,
)
from cadkit.task_schema import CadTask


BOX_PROGRAM = """
import cadquery as cq

result = cq.Workplane("XY").box(60, 40, 10)
"""

FILTED_PROGRAM = """
import cadquery as cq

result = cq.Workplane("XY").box(60, 40, 10).edges("|Z").fillet(3)
"""


def make_task(**overrides) -> CadTask:
    raw = {
        "task_id": "box-001",
        "instruction": "Create a 60x40x10 mm rectangular block.",
        "units": "mm",
        "constraints": {
            "expected_solid_count": 1,
            "bbox_size": {"x": 60.0, "y": 40.0, "z": 10.0},
            "volume": {"target": 24000.0},
        },
        "tolerances": {"length": 0.01, "volume_rel": 0.001},
        "output_format": "step",
    }
    raw.update(overrides)
    return CadTask.from_dict(raw)


def run(program, task, workdir, **kwargs):
    return execute_program(program, task=task, workdir=workdir, **kwargs)


# ---------------------------------------------------------------------------
# success path
# ---------------------------------------------------------------------------
def test_successful_run_produces_all_artifacts(cad_workdir):
    task = make_task()
    result = run(BOX_PROGRAM, task, cad_workdir / "run1")

    assert result["status"] == "success"
    assert result["failure_type"] is None
    assert result["constraints"]["passed"] is True
    assert result["constraints"]["failed_checks"] == []

    report = json.loads(open(result["report_path"], encoding="utf-8").read())
    assert report["schema_version"] == "0.1.0"
    assert report["task_id"] == "box-001"
    assert report["shape"]["is_valid"] is True
    assert report["shape"]["volume"] == pytest.approx(24000.0, abs=1e-3)
    assert report["execution"]["status"] == "success"
    assert report["execution"]["failure_type"] is None
    assert report["constraints"]["passed"] is True

    workdir = cad_workdir / "run1"
    assert (workdir / PROGRAM_FILENAME).read_text(encoding="utf-8") == BOX_PROGRAM
    assert (workdir / STEP_FILENAME).exists()
    assert (workdir / EXECUTION_FILENAME).exists()
    assert (workdir / REPORT_FILENAME).exists()
    assert (workdir / RUNNER_RESULT_FILENAME).exists()
    assert result["step_path"] and result["step_path"].endswith(STEP_FILENAME)


def test_relative_workdir_is_resolved_by_the_parent(cad_workdir, monkeypatch):
    """The child runs with cwd=workdir; a relative path must not be re-resolved there."""
    monkeypatch.chdir(cad_workdir)
    result = run(BOX_PROGRAM, make_task(), "relrun")

    assert result["status"] == "success"
    expected = cad_workdir / "relrun"
    assert Path(result["report_path"]).parent == expected.resolve()
    assert (expected / STEP_FILENAME).exists()
    # no nested "relrun/relrun" or "relrun/<save path>" tree was created
    assert not (expected / "relrun").exists()
    assert not (expected / "results").exists()


def test_roundtrip_is_reported_for_step_output(cad_workdir):
    result = run(BOX_PROGRAM, make_task(), cad_workdir / "run2")

    assert result["roundtrip"]["passed"] is True
    assert result["roundtrip"]["differences"]["volume_rel_error"] < 1e-6


def test_roundtrip_can_be_disabled(cad_workdir):
    result = run(BOX_PROGRAM, make_task(), cad_workdir / "run3", verify_roundtrip=False)

    assert result["status"] == "success"
    assert result["roundtrip"] is None


def test_output_format_none_skips_step(cad_workdir):
    task = make_task(output_format="none")
    workdir = cad_workdir / "run4"
    result = run(BOX_PROGRAM, task, workdir)

    assert result["status"] == "success"
    assert not (workdir / STEP_FILENAME).exists()
    assert result["step_path"] is None
    assert result["report"]["shape"]["solid_count"] == 1


# ---------------------------------------------------------------------------
# grading failures (program ran fine, geometry is wrong)
# ---------------------------------------------------------------------------
def test_dimension_mismatch_is_classified(cad_workdir):
    task = make_task()
    program = 'import cadquery as cq\n\nresult = cq.Workplane("XY").box(20, 20, 20)\n'
    result = run(program, task, cad_workdir / "run5")

    assert result["status"] == "success"
    assert result["failure_type"] == "dimension_mismatch"
    assert result["constraints"]["passed"] is False
    assert "bbox_x" in result["constraints"]["failed_checks"]


def test_unexpected_solid_count_is_classified(cad_workdir):
    program = (
        'import cadquery as cq\n\n'
        'result = cq.Workplane("XY").box(10, 10, 10).union('
        'cq.Workplane("XY").center(30, 0).box(10, 10, 10))\n'
    )
    result = run(program, make_task(), cad_workdir / "run6")

    assert result["failure_type"] == "unexpected_solid_count"
    assert "expected_solid_count" in result["constraints"]["failed_checks"]


# ---------------------------------------------------------------------------
# execution failures
# ---------------------------------------------------------------------------
def test_kernel_operation_failure_is_classified(cad_workdir):
    program = (
        'import cadquery as cq\n\n'
        'result = cq.Workplane("XY").box(10, 10, 10).edges("|Z").fillet(500)\n'
    )
    result = run(program, make_task(), cad_workdir / "run7")

    assert result["status"] == "kernel_operation_failed"
    assert result["failure_type"] == "kernel_operation_failed"
    assert "NotDone" in json.dumps(result["exception"])
    assert result["step_path"] is None


def test_runtime_error_is_classified(cad_workdir):
    result = run("result = 1 / 0\n", make_task(), cad_workdir / "run8")

    assert result["status"] == "runtime_error"
    assert result["exception"]["type"] == "ZeroDivisionError"
    assert "ZeroDivisionError" in result["exception"]["traceback_tail"]


def test_missing_result_variable(cad_workdir):
    result = run("x = 1\n", make_task(), cad_workdir / "run9")

    assert result["status"] == "no_result"


def test_invalid_result_type(cad_workdir):
    result = run("result = 'not a shape'\n", make_task(), cad_workdir / "run10")

    assert result["status"] == "invalid_result"


def test_timeout_is_enforced(cad_workdir):
    result = run("while True:\n    pass\n", make_task(), cad_workdir / "run11", timeout_s=2.0)

    assert result["status"] == "timeout"
    assert result["failure_type"] == "timeout"
    assert result["duration_s"] < 30
    assert not (cad_workdir / "run11" / RUNNER_RESULT_FILENAME).exists()


# ---------------------------------------------------------------------------
# rejected before any child process is started
# ---------------------------------------------------------------------------
def test_syntax_error_is_rejected_without_child(cad_workdir):
    workdir = cad_workdir / "run12"
    result = run("result = (\n", make_task(), workdir)

    assert result["status"] == "syntax_error"
    assert result["child"] is None
    assert not (workdir / RUNNER_RESULT_FILENAME).exists()
    assert (workdir / PROGRAM_FILENAME).exists()  # kept for debugging


def test_forbidden_api_is_rejected_without_child(cad_workdir):
    workdir = cad_workdir / "run13"
    result = run("import os\n\nresult = None\n", make_task(), workdir)

    assert result["status"] == "forbidden_api"
    assert result["child"] is None
    assert result["exception"]["violations"]
    assert not (workdir / RUNNER_RESULT_FILENAME).exists()


# ---------------------------------------------------------------------------
# reproducibility & spec translation
# ---------------------------------------------------------------------------
def test_two_runs_of_same_program_agree(cad_workdir):
    task = make_task()
    first = run(FILTED_PROGRAM, task, cad_workdir / "run14")
    second = run(FILTED_PROGRAM, task, cad_workdir / "run15")

    assert first["status"] == second["status"] == "success"
    assert first["report"]["shape"] == second["report"]["shape"]
    assert first["report"]["topology"] == second["report"]["topology"]
    assert first["constraints"] == second["constraints"]

    first_exec = json.loads(open(first["execution_path"], encoding="utf-8").read())
    second_exec = json.loads(open(second["execution_path"], encoding="utf-8").read())
    assert first_exec["program_sha256"] == second_exec["program_sha256"]


def test_spec_from_task_applies_default_tolerances():
    task = make_task()
    spec = spec_from_task(task)

    assert spec["bbox_size"]["tolerance"] == pytest.approx(0.01)
    assert spec["volume"]["rel_tolerance"] == pytest.approx(0.001)
    # the task object itself must not be mutated
    assert "tolerance" not in task.constraints["bbox_size"]


def test_spec_from_task_keeps_explicit_tolerances():
    task = make_task(
        constraints={"bbox_size": {"x": 60.0, "tolerance": 0.5}},
    )
    spec = spec_from_task(task)

    assert spec["bbox_size"]["tolerance"] == pytest.approx(0.5)


def test_make_run_dir_is_unique(cad_workdir):
    from cadkit.executor import make_run_dir

    first = make_run_dir(cad_workdir)
    second = make_run_dir(cad_workdir)

    assert first != second
    assert first.is_dir() and second.is_dir()
