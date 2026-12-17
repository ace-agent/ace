"""Tests for the read-only experiment browser (app/experiments.py)."""

import json
from pathlib import Path

import pytest

from app import experiments


def _write_case_workdir(base: Path, task_id: str, name: str, *, passed: bool, program: str):
    workdir = base / "cad_runs" / task_id / name
    workdir.mkdir(parents=True, exist_ok=True)
    (workdir / "program.py").write_text(program, encoding="utf-8")
    report = {
        "shape": {"is_valid": True, "solid_count": 1, "bbox_size": [10.0, 10.0, 10.0],
                  "volume": 1000.0, "area": 600.0},
        "topology": {"faces": 6, "edges": 12, "cylinders": []},
        "constraints": {
            "passed": passed,
            "failed_checks": [] if passed else ["volume"],
            "checks": [{"name": "volume", "passed": passed, "expected": 1000.0,
                        "actual": 1000.0 if passed else 900.0}],
        },
    }
    (workdir / "geometry_report.json").write_text(json.dumps(report), encoding="utf-8")
    execution = {
        "status": "success", "failure_type": None if passed else "constraint_violation",
        "exception": None, "roundtrip": {"passed": True}, "child_duration_s": 1.0,
    }
    (workdir / "execution.json").write_text(json.dumps(execution), encoding="utf-8")
    return workdir


def _seed_run(cad_workdir):
    results = cad_workdir / "results"
    eval_dir = results / "demo" / "B4" / "r1" / "adapt"
    wd1 = _write_case_workdir(eval_dir, "t1", "aaa", passed=False, program="BAD")
    wd2 = _write_case_workdir(eval_dir, "t1", "bbb", passed=True, program="GOOD")
    summary = {
        "stats": {},
        "executions": [
            {"task_id": "t1", "status": "success", "failure_type": "constraint_violation",
             "constraints_passed": False, "failed_checks": ["volume"], "workdir": str(wd1),
             "program_sha256": "bad"},
            {"task_id": "t1", "status": "success", "failure_type": None,
             "constraints_passed": True, "failed_checks": [], "workdir": str(wd2),
             "program_sha256": "good"},
        ],
    }
    (eval_dir / "cad_execution_summary.json").write_text(json.dumps(summary), encoding="utf-8")
    return results


def test_discover_and_list_cases(cad_workdir, monkeypatch):
    results = _seed_run(cad_workdir)
    monkeypatch.setattr(experiments, "RESULTS_DIR", results)

    runs = experiments.discover_runs()
    assert [run["id"] for run in runs] == ["demo/B4/r1/adapt"]
    assert runs[0]["cases"] == 1 and runs[0]["executions"] == 2 and runs[0]["passed"] == 1

    listed = experiments.list_cases("demo/B4/r1/adapt")
    assert listed["run"]["cases"] == 1
    assert listed["cases"][0]["task_id"] == "t1"
    assert listed["cases"][0]["executions"] == 2
    assert listed["cases"][0]["is_correct"] is True


def test_case_detail_contains_executions_and_checks(cad_workdir, monkeypatch):
    results = _seed_run(cad_workdir)
    monkeypatch.setattr(experiments, "RESULTS_DIR", results)

    detail = experiments.case_detail("demo/B4/r1/adapt", "t1", cad_workdir / "state")

    assert detail["final_index"] == 1
    assert len(detail["executions"]) == 2
    assert detail["executions"][0]["is_correct"] is False
    assert detail["executions"][1]["is_correct"] is True
    assert detail["executions"][1]["program"] == "GOOD"
    assert detail["executions"][0]["checks"][0]["name"] == "volume"
    assert detail["executions"][0]["failed_checks"] == ["volume"]
    # the final (passing) execution has no failure reason
    assert detail["failure_reason"].startswith("通过")
    assert detail["ground_truth"]["available"] is False
    assert detail["executions"][1]["stl_url"] is None  # no model.step in the fake workdir


def test_failure_reason_for_failed_case(cad_workdir, monkeypatch):
    results = _seed_run(cad_workdir)
    monkeypatch.setattr(experiments, "RESULTS_DIR", results)

    detail = experiments.case_detail("demo/B4/r1/adapt", "t1", cad_workdir / "state")
    reason = experiments._failure_reason(detail["executions"][0])
    assert "volume" in reason


def test_invalid_run_ids_are_rejected(cad_workdir, monkeypatch):
    results = _seed_run(cad_workdir)
    monkeypatch.setattr(experiments, "RESULTS_DIR", results)

    for bad in ("demo/B4/r1", "demo/B4/r1/other", "demo/../r1/adapt", "no/such/run/eval"):
        with pytest.raises(KeyError):
            experiments.list_cases(bad)


def test_ensure_gt_supports_private_reference_program(cad_workdir):
    """Imported tasks (no generator_params) rebuild GT from _reference_program."""
    task = {
        "task_id": "fc-test-0001",
        "instruction": "Create a 20 x 10 x 5 mm box centred at the origin.",
        "units": "mm",
        "coordinate_system": {},
        "constraints": {"expected_solid_count": 1},
        "tolerances": {"length": 0.01, "volume_rel": 0.001},
        "output_format": "step",
        "metadata": {
            "_reference_program": 'import cadquery as cq\nresult = cq.Workplane("XY").box(20.0, 10.0, 5.0)\n'
        },
    }
    info = experiments.ensure_gt(task, cad_workdir / "state")
    assert info["available"] is True
    assert info["status"] == "success"
    assert info["constraints_passed"] is True
    assert "result =" in info["program"]
    assert info["stl_url"]


def test_ensure_gt_unavailable_without_reference():
    info = experiments.ensure_gt({"task_id": "x", "metadata": {}}, Path("."))
    assert info["available"] is False
    assert "reference" in info["reason"].lower() or "参考" in info["reason"]
