"""Metrics recomputation from run artifacts (no LLM, no CAD)."""

import json

import pytest

from eval.cad.metrics import aggregate_metrics, compute_metrics, load_json


def _write(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def _build_run(root):
    good = root / "cad_runs" / "t1" / "aaa"
    bad = root / "cad_runs" / "t1" / "bbb"
    _write(
        good / "geometry_report.json",
        {"shape": {"is_valid": True, "is_null": False}, "topology": {}},
    )
    _write(good / "execution.json", {"child_duration_s": 1.5, "artifacts": {"step": "model.step"}})
    _write(bad / "execution.json", {"child_duration_s": 1.5, "artifacts": {"step": None}})

    _write(
        root / "cad_execution_summary.json",
        {
            "stats": {
                "task_name": "cad_seed",
                "executions": 2,
                "graded_correct": 1,
                "by_status": {"success": 1, "kernel_operation_failed": 1},
                "by_failure_type": {"kernel_operation_failed": 1},
                "errors": {},
            },
            "executions": [
                {"status": "success", "failure_type": None, "constraints_passed": True,
                 "failed_checks": [], "task_id": "t1", "workdir": str(good),
                 "program_sha256": "a"},
                {"status": "kernel_operation_failed", "failure_type": "kernel_operation_failed",
                 "constraints_passed": False, "failed_checks": [], "task_id": "t1",
                 "workdir": str(bad), "program_sha256": "b"},
            ],
        },
    )
    _write(
        root / "playbook_quality.json",
        {
            "entries_total": 5,
            "non_parametric_rate": 0.0,
            "evidence_coverage_rate": 1.0,
            "by_status": {"candidate": 5},
        },
    )
    logs = root / "ace_run_20260101_000000_cad_seed_offline" / "detailed_llm_logs"
    _write(logs / "generator_1.json", {"prompt_num_tokens": 100, "response_num_tokens": 50})
    _write(logs / "generator_2.json", {"error": "boom"})
    return root


def test_metrics_are_recomputed_from_artifacts(cad_workdir):
    metrics = compute_metrics(_build_run(cad_workdir))

    assert metrics["executions"] == 2
    assert metrics["graded_correct"] == 1
    assert metrics["program_execution_success_rate"] == pytest.approx(0.5)
    assert metrics["valid_shape_rate"] == pytest.approx(0.5)
    assert metrics["constraint_satisfaction_rate"] == pytest.approx(0.5)
    assert metrics["step_artifact_rate"] == pytest.approx(0.5)
    assert metrics["cad_wall_clock_s"] == pytest.approx(3.0)
    assert metrics["llm_calls"] == 1
    assert metrics["prompt_tokens"] == 100
    assert metrics["completion_tokens"] == 50
    assert metrics["llm_error_calls"] == 1
    assert metrics["non_parametric_entry_rate"] == 0.0
    assert metrics["evidence_coverage_rate"] == 1.0
    assert metrics["playbook_entries"] == 5
    assert metrics["by_status"] == {"success": 1, "kernel_operation_failed": 1}


def test_missing_files_yield_zeroes(cad_workdir):
    metrics = compute_metrics(cad_workdir)

    assert metrics["executions"] == 0
    assert metrics["constraint_satisfaction_rate"] == 0.0
    assert metrics["llm_calls"] == 0
    assert metrics["playbook_entries"] == 0


def test_load_json_is_bom_tolerant(cad_workdir):
    path = cad_workdir / "bom.json"
    path.write_text('\ufeff{"a": 1}', encoding="utf-8")

    assert load_json(path) == {"a": 1}
    assert load_json(cad_workdir / "missing.json", default={"fallback": True}) == {"fallback": True}


def test_aggregate_metrics_reports_mean_and_std(cad_workdir):
    first = compute_metrics(_build_run(cad_workdir / "run_a"))
    second = compute_metrics(_build_run(cad_workdir / "run_b"))

    aggregated = aggregate_metrics([first, second])

    assert aggregated["runs"] == 2
    assert aggregated["constraint_satisfaction_rate_mean"] == pytest.approx(0.5)
    assert aggregated["constraint_satisfaction_rate_std"] == pytest.approx(0.0)
    assert aggregated["executions"] == 4
    assert aggregated["llm_calls"] == 2
    assert aggregated["prompt_tokens"] == 200


def test_aggregate_metrics_handles_empty_input():
    assert aggregate_metrics([]) == {}


def test_graded_correct_requires_execution_success(cad_workdir):
    """A STEP that re-imports invalid is a failed deliverable even if checks passed."""
    run_root = cad_workdir / "run"
    workdir = run_root / "cad_runs" / "task-1" / "abc"
    workdir.mkdir(parents=True)
    (workdir / "execution.json").write_text(
        json.dumps({"artifacts": {"step": "model.step"}, "child_duration_s": 2.0}),
        encoding="utf-8",
    )
    (workdir / "geometry_report.json").write_text(
        json.dumps({"shape": {"is_valid": True, "is_null": False}}), encoding="utf-8"
    )
    summary = {
        "stats": {"by_status": {"success": 1, "step_roundtrip_mismatch": 1},
                  "by_failure_type": {"step_roundtrip_mismatch": 1}},
        "executions": [
            {"task_id": "ok", "status": "success", "constraints_passed": True,
             "workdir": str(workdir)},
            {"task_id": "roundtrip", "status": "step_roundtrip_mismatch",
             "constraints_passed": True, "workdir": str(workdir)},
        ],
    }
    (run_root / "cad_execution_summary.json").write_text(json.dumps(summary), encoding="utf-8")

    metrics = compute_metrics(run_root)

    assert metrics["executions"] == 2
    assert metrics["graded_correct"] == 1
    assert metrics["constraints_passed_only"] == 2
    assert metrics["constraint_satisfaction_rate"] == pytest.approx(0.5)
    assert metrics["program_execution_success_rate"] == pytest.approx(0.5)
