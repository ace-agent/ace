"""Controlled execution of generated CAD programs.

Flow (everything except grading happens in a child process):

    1. static policy check          -> syntax_error / forbidden_api (no child)
    2. write program.py + task.json -> isolated workdir
    3. python -m cadkit.runner      -> exec, export STEP, inspect, round-trip
    4. read runner_result.json      -> status + inspection report
    5. grading in the parent        -> validator.validate(report, spec)
    6. write execution.json + geometry_report.json

Artifacts per run:

    program.py            generated CadQuery program (untrusted)
    model.step            exported geometry (when output_format == "step")
    runner_result.json    raw result written by the child
    execution.json        status, timing, child stdout/stderr tail
    geometry_report.json  evidence report (inspection + constraints)
"""

from __future__ import annotations

import copy
import hashlib
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

from . import evidence
from .sandbox import check_program_source, child_python, run_child
from .task_schema import CadTask
from .validator import validate

__all__ = [
    "execute_program",
    "make_run_dir",
    "spec_from_task",
    "PROGRAM_FILENAME",
    "STEP_FILENAME",
    "EXECUTION_FILENAME",
    "REPORT_FILENAME",
    "RUNNER_RESULT_FILENAME",
]

PROGRAM_FILENAME = "program.py"
STEP_FILENAME = "model.step"
EXECUTION_FILENAME = "execution.json"
REPORT_FILENAME = "geometry_report.json"
RUNNER_RESULT_FILENAME = "runner_result.json"


def make_run_dir(root: Any, prefix: str = "run") -> Path:
    """Create a unique run directory under ``root``."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    directory = Path(root) / f"{prefix}_{stamp}_{uuid.uuid4().hex[:6]}"
    directory.mkdir(parents=True, exist_ok=False)
    return directory


def spec_from_task(task: CadTask) -> Dict[str, Any]:
    """Translate task constraints + default tolerances into a validator spec."""
    spec = copy.deepcopy(task.constraints) or {}

    tolerances = task.tolerances or {}
    if isinstance(spec.get("bbox_size"), dict):
        spec["bbox_size"].setdefault("tolerance", float(tolerances.get("length", 0.01)))
    if isinstance(spec.get("volume"), dict):
        spec["volume"].setdefault(
            "rel_tolerance", float(tolerances.get("volume_rel", 1e-3))
        )
    return spec


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _write_json(path: Path, payload: Dict[str, Any]) -> None:
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8"
    )


def _failure_type(
    status: str, constraints: Dict[str, Any]
) -> Optional[str]:
    """Single failure label for the Reflector's taxonomy."""
    if status != "success":
        return status
    failed = constraints.get("failed_checks") or []
    if not failed:
        return None
    if "shape_not_null" in failed:
        return "null_shape"
    if "shape_valid" in failed:
        return "invalid_shape"
    if "expected_solid_count" in failed:
        return "unexpected_solid_count"
    if any(name.startswith(("bbox_", "volume")) for name in failed):
        return "dimension_mismatch"
    return "constraint_violation"


def execute_program(
    program_source: str,
    *,
    task: CadTask,
    workdir: Any,
    timeout_s: float = 120.0,
    verify_roundtrip: bool = True,
) -> Dict[str, Any]:
    """Run one generated program against one task and return all artifacts.

    Never raises for bad generated code: failures are reported as a status.
    """
    # Resolve first: the child process runs with cwd=workdir, so a relative path
    # would be re-interpreted by the child against its own directory.
    workdir = Path(workdir).resolve()
    workdir.mkdir(parents=True, exist_ok=True)

    program_path = workdir / PROGRAM_FILENAME
    program_path.write_text(program_source, encoding="utf-8")

    task_snapshot = {
        "task_id": task.task_id,
        "units": task.units,
        "constraints": task.constraints,
        "tolerances": task.tolerances,
        "output_format": task.output_format,
        "verify_roundtrip": bool(verify_roundtrip),
    }
    _write_json(workdir / "task.json", task_snapshot)

    started = datetime.now(timezone.utc)
    violations = check_program_source(program_source)

    if violations:
        status = "syntax_error" if violations[0].startswith("syntax error") else "forbidden_api"
        return _finish(
            workdir=workdir,
            task=task,
            status=status,
            exception={"type": "ProgramPolicy", "violations": violations},
            inspection=None,
            step=None,
            roundtrip=None,
            child=None,
            duration_s=0.0,
            program_source=program_source,
            started=started,
            constraints={"passed": None, "checks": [], "failed_checks": []},
        )

    child = run_child(
        [child_python(), "-m", "cadkit.runner", str(workdir)],
        cwd=workdir,
        timeout_s=timeout_s,
    )

    runner_path = workdir / RUNNER_RESULT_FILENAME
    runner_payload: Dict[str, Any] = {}
    if runner_path.exists():
        try:
            runner_payload = json.loads(runner_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            runner_payload = {"status": "inner_error", "exception": {"type": type(exc).__name__, "message": str(exc)}}

    if child["timed_out"]:
        status = "timeout"
        exception = {"type": "Timeout", "message": child.get("error") or "timeout"}
    elif not runner_payload:
        status = "inner_error"
        exception = {
            "type": "MissingRunnerResult",
            "message": child.get("error") or "runner produced no result file",
            "returncode": child["returncode"],
        }
    else:
        status = runner_payload.get("status", "unknown")
        exception = runner_payload.get("exception")

    inspection = runner_payload.get("inspection")
    constraints: Dict[str, Any] = {"passed": None, "checks": [], "failed_checks": []}
    if inspection is not None:
        constraints = validate(inspection, spec_from_task(task))

    return _finish(
        workdir=workdir,
        task=task,
        status=status,
        exception=exception,
        inspection=inspection,
        step=runner_payload.get("step"),
        roundtrip=runner_payload.get("roundtrip"),
        child=child,
        duration_s=float(child.get("duration_s") or 0.0),
        program_source=program_source,
        started=started,
        constraints=constraints,
    )


def _finish(
    *,
    workdir: Path,
    task: CadTask,
    status: str,
    exception: Any,
    inspection: Optional[Dict[str, Any]],
    step: Any,
    roundtrip: Any,
    child: Optional[Dict[str, Any]],
    duration_s: float,
    program_source: str,
    started: datetime,
    constraints: Dict[str, Any],
) -> Dict[str, Any]:
    total_duration = (datetime.now(timezone.utc) - started).total_seconds()
    failure_type = _failure_type(status, constraints)

    report = evidence.make_report(
        task_id=task.task_id,
        units=task.units,
        inspection=inspection or {},
        execution={
            "status": status,
            "failure_type": failure_type,
            "exception": exception,
            "duration_s": round(duration_s, 3),
            "roundtrip": roundtrip,
        },
        constraints=constraints,
    )
    report_path = workdir / REPORT_FILENAME
    evidence.save_report(report, report_path)

    step_path = workdir / STEP_FILENAME
    execution = {
        "task_id": task.task_id,
        "status": status,
        "failure_type": failure_type,
        "exception": exception,
        "started_at": started.isoformat(timespec="seconds"),
        "child_duration_s": round(duration_s, 3),
        "total_duration_s": round(total_duration, 3),
        "program_sha256": hashlib.sha256(program_source.encode("utf-8")).hexdigest(),
        "program_lines": len(program_source.splitlines()),
        "child": child,
        "artifacts": {
            "workdir": str(workdir),
            "program": str(workdir / PROGRAM_FILENAME),
            "step": str(step_path) if step_path.exists() else None,
            "geometry_report": str(report_path),
        },
    }
    execution_path = workdir / EXECUTION_FILENAME
    _write_json(execution_path, execution)

    return {
        "status": status,
        "failure_type": failure_type,
        "exception": exception,
        "duration_s": round(duration_s, 3),
        "constraints": constraints,
        "report": report,
        "workdir": str(workdir),
        "program_path": str(workdir / PROGRAM_FILENAME),
        "step_path": str(step_path) if step_path.exists() else None,
        "report_path": str(report_path),
        "execution_path": str(execution_path),
        "child": child,
        "step": step,
        "roundtrip": roundtrip,
    }
