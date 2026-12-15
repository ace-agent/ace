"""Offline metrics for CAD runs (Phase 6).

Everything is recomputed from the artifacts a run leaves behind, so any past
experiment can be re-scored without re-running the LLM:

    <run_root>/cad_execution_summary.json     per-execution status + workdir
    <run_root>/playbook_quality.json          sidecar-tracked playbook quality
    <run_root>/ace_run_*/detailed_llm_logs/*  one JSON per LLM call
    <workdir>/execution.json                  child duration, program hash
    <workdir>/geometry_report.json            kernel-measured shape facts

The metric names are the ones referenced in the research plan (§8.2).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

__all__ = [
    "compute_metrics",
    "aggregate_metrics",
    "load_json",
    "METRIC_NAMES",
]

METRIC_NAMES = (
    "program_execution_success_rate",
    "valid_shape_rate",
    "constraint_satisfaction_rate",
    "step_artifact_rate",
    "cad_wall_clock_s",
    "llm_calls",
    "prompt_tokens",
    "completion_tokens",
    "llm_error_calls",
    "non_parametric_entry_rate",
    "evidence_coverage_rate",
    "playbook_entries",
)


def load_json(path: Any, default: Any = None) -> Any:
    """Read JSON tolerantly (missing / BOM / malformed -> default)."""
    if path is None:
        return default
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return default


def _find_one(root: Path, name: str) -> Optional[Path]:
    direct = root / name
    if direct.exists():
        return direct
    matches = sorted(root.rglob(name))
    return matches[-1] if matches else None


def compute_metrics(run_root: Any) -> Dict[str, Any]:
    """Compute the experiment metrics for one run directory."""
    root = Path(run_root)
    summary_path = _find_one(root, "cad_execution_summary.json")
    summary = load_json(summary_path, default={}) or {}
    executions: List[Dict[str, Any]] = list(summary.get("executions") or [])
    stats = summary.get("stats") or {}

    total = len(executions)
    succeeded = sum(1 for item in executions if item.get("status") == "success")
    # An execution counts as correct only when it succeeded *and* every
    # constraint passed - the same rule as DataProcessor.answer_is_correct
    # (a STEP that re-imports as an invalid shape is a failed deliverable even
    # if the in-memory constraints held).
    constraint_ok = sum(
        1
        for item in executions
        if item.get("status") == "success" and item.get("constraints_passed") is True
    )

    valid_shapes = 0
    step_artifacts = 0
    cad_seconds = 0.0
    for item in executions:
        workdir = Path(item.get("workdir") or "")
        report = load_json(workdir / "geometry_report.json", default={}) or {}
        shape = report.get("shape") or {}
        if shape.get("is_valid") is True and shape.get("is_null") is False:
            valid_shapes += 1
        execution = load_json(workdir / "execution.json", default={}) or {}
        if (execution.get("artifacts") or {}).get("step"):
            step_artifacts += 1
        cad_seconds += float(execution.get("child_duration_s") or 0.0)

    # -- LLM usage ----------------------------------------------------------
    logs = list(root.rglob("detailed_llm_logs/*.json"))
    prompt_tokens = 0
    completion_tokens = 0
    error_calls = 0
    counted = 0
    for path in logs:
        record = load_json(path, default={}) or {}
        if record.get("error"):
            error_calls += 1
            continue
        if "prompt_num_tokens" not in record:
            continue
        counted += 1
        prompt_tokens += int(record.get("prompt_num_tokens") or 0)
        completion_tokens += int(record.get("response_num_tokens") or 0)

    # -- playbook -----------------------------------------------------------
    quality = load_json(_find_one(root, "playbook_quality.json"), default={}) or {}

    metrics = {
        "run_root": str(root),
        "executions": total,
        "graded_correct": constraint_ok,
        "constraints_passed_only": sum(
            1 for item in executions if item.get("constraints_passed") is True
        ),
        "by_status": stats.get("by_status") or {},
        "by_failure_type": stats.get("by_failure_type") or {},
        "program_execution_success_rate": (succeeded / total) if total else 0.0,
        "valid_shape_rate": (valid_shapes / total) if total else 0.0,
        "constraint_satisfaction_rate": (constraint_ok / total) if total else 0.0,
        "step_artifact_rate": (step_artifacts / total) if total else 0.0,
        "cad_wall_clock_s": round(cad_seconds, 3),
        "llm_calls": counted,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "llm_error_calls": error_calls,
        "non_parametric_entry_rate": float(quality.get("non_parametric_rate") or 0.0),
        "evidence_coverage_rate": float(quality.get("evidence_coverage_rate") or 0.0),
        "playbook_entries": int(quality.get("entries_total") or 0),
        "playbook_status": quality.get("by_status") or {},
    }
    return metrics


def aggregate_metrics(runs: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    """Aggregate several ``compute_metrics`` results (mean +/- std for rates)."""
    items = [run for run in runs if run]
    if not items:
        return {}

    def _mean(values: List[float]) -> float:
        return sum(values) / len(values) if values else 0.0

    def _std(values: List[float]) -> float:
        if len(values) < 2:
            return 0.0
        mean = _mean(values)
        variance = sum((value - mean) ** 2 for value in values) / (len(values) - 1)
        return variance ** 0.5

    aggregated: Dict[str, Any] = {"runs": len(items)}
    for name in METRIC_NAMES:
        values = [float(item.get(name) or 0.0) for item in items]
        aggregated[f"{name}_mean"] = round(_mean(values), 4)
        if name.endswith("_rate"):
            aggregated[f"{name}_std"] = round(_std(values), 4)
    aggregated["executions"] = sum(int(item.get("executions") or 0) for item in items)
    aggregated["llm_calls"] = sum(int(item.get("llm_calls") or 0) for item in items)
    aggregated["prompt_tokens"] = sum(int(item.get("prompt_tokens") or 0) for item in items)
    aggregated["completion_tokens"] = sum(
        int(item.get("completion_tokens") or 0) for item in items
    )
    return aggregated
