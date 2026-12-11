"""Standardised geometry evidence report: schema, normalisation, serialisation.

The report is the *only* channel through which the CAD kernel's facts reach the
Reflector. Every numeric field in it is produced by ``geometry_inspector`` /
``step_io``; this module never invents geometry values.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

__all__ = [
    "SCHEMA_VERSION",
    "make_report",
    "build_reflection_brief",
    "round_floats",
    "to_json",
    "save_report",
    "load_report",
]

#: Report schema version. Fields are only ever added, never re-purposed.
SCHEMA_VERSION = "0.1.0"

_DEFAULT_CONSTRAINTS: Dict[str, Any] = {"passed": None, "checks": [], "failed_checks": []}
_DEFAULT_EXECUTION: Dict[str, Any] = {"status": "not_run", "exception": None}


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def make_report(
    *,
    task_id: Optional[str] = None,
    units: str = "mm",
    inspection: Optional[Dict[str, Any]] = None,
    execution: Optional[Dict[str, Any]] = None,
    constraints: Optional[Dict[str, Any]] = None,
    generated_at: Optional[str] = None,
) -> Dict[str, Any]:
    """Assemble the top-level evidence report from its parts.

    Args:
        task_id: task identifier, if any.
        units: length unit for every geometric value in the report.
        inspection: output of ``geometry_inspector.inspect*``.
        execution: execution status block (Phase 2 fills this in).
        constraints: output of ``validator.validate``.
        generated_at: override for tests; defaults to current UTC time.
    """
    data = inspection or {}
    return {
        "schema_version": SCHEMA_VERSION,
        "task_id": task_id,
        "generated_at": generated_at or _utcnow(),
        "units": data.get("units", units),
        "kernel": data.get("kernel", {}),
        "execution": dict(execution) if execution is not None else dict(_DEFAULT_EXECUTION),
        "shape": data.get("shape", {}),
        "topology": data.get("topology", {}),
        "constraints": (
            dict(constraints) if constraints is not None else dict(_DEFAULT_CONSTRAINTS)
        ),
    }


def build_reflection_brief(
    report: Dict[str, Any],
    task: Any = None,
    *,
    max_cylinders: int = 5,
    max_message_chars: int = 300,
) -> Dict[str, Any]:
    """Condense an evidence report into a small, citable brief for the Reflector.

    The brief is the *only* geometry input the Reflector sees, so it must be:

    * **deterministic** - same report in, same brief out;
    * **faithful** - every value is copied from the report, never re-derived;
    * **citable** - each section carries stable ``evidence_refs`` that the
      reflection parser validates against;
    * **bounded** - cylinders are truncated, messages shortened, floats rounded,
      so a brief stays within a small token budget regardless of part complexity.

    Args:
        report: evidence report produced by ``executor.execute_program``.
        task: optional ``CadTask``/dict used only when the report has no
            constraint checks (e.g. execution failed before inspection).
        max_cylinders: how many cylindrical faces to spell out.
        max_message_chars: truncation for exception messages.
    """
    report = report or {}
    shape = report.get("shape") or {}
    topology = report.get("topology") or {}
    execution = report.get("execution") or {}
    checks = (report.get("constraints") or {}).get("checks") or []
    check_map = {check.get("name"): check for check in checks if isinstance(check, dict)}

    task_constraints = {}
    if task is not None:
        task_constraints = getattr(task, "constraints", None) or (
            task.get("constraints") if isinstance(task, dict) else {}
        ) or {}

    refs: List[str] = []

    def _ref(name: str) -> str:
        refs.append(name)
        return name

    # -- expected (from checks first, then the task definition) --------------
    expected: Dict[str, Any] = {}
    solid_check = check_map.get("expected_solid_count")
    if solid_check is not None:
        expected["solid_count"] = solid_check.get("expected")
        _ref("expected.solid_count")
    elif "expected_solid_count" in task_constraints:
        expected["solid_count"] = task_constraints["expected_solid_count"]
        _ref("expected.solid_count")

    bbox_checks = [check_map.get(f"bbox_{axis}") for axis in ("x", "y", "z")]
    if all(check is not None for check in bbox_checks):
        expected["bbox_size"] = [round_floats(check.get("expected")) for check in bbox_checks]
        _ref("expected.bbox_size")
    elif isinstance(task_constraints.get("bbox_size"), dict):
        spec = task_constraints["bbox_size"]
        expected["bbox_size"] = [spec.get(axis) for axis in ("x", "y", "z")]
        _ref("expected.bbox_size")

    volume_check = check_map.get("volume")
    if volume_check is not None:
        expected["volume"] = round_floats(volume_check.get("expected"))
        _ref("expected.volume")
    elif isinstance(task_constraints.get("volume"), dict):
        expected["volume"] = round_floats(task_constraints["volume"].get("target"))
        _ref("expected.volume")

    # -- actual --------------------------------------------------------------
    actual: Dict[str, Any] = {
        "is_null": shape.get("is_null"),
        "is_valid": shape.get("is_valid"),
        "solid_count": shape.get("solid_count"),
        "bbox_size": round_floats(shape.get("bbox_size")),
        "volume": round_floats(shape.get("volume")),
        "faces": topology.get("faces"),
        "edges": topology.get("edges"),
    }
    for key in ("is_null", "is_valid", "solid_count", "bbox_size", "volume", "faces", "edges"):
        _ref(f"actual.{key}")

    # -- execution -----------------------------------------------------------
    execution_brief: Dict[str, Any] = {
        "status": execution.get("status"),
        "failure_type": execution.get("failure_type"),
    }
    _ref("execution.status")
    _ref("execution.failure_type")

    exception = execution.get("exception") or {}
    if isinstance(exception, dict) and (exception.get("type") or exception.get("message")):
        execution_brief["exception_type"] = exception.get("type")
        message = exception.get("message") or ""
        if exception.get("violations"):
            message = "; ".join(str(item) for item in exception["violations"])
        execution_brief["exception_message"] = str(message)[:max_message_chars]
        _ref("execution.exception_type")
        _ref("execution.exception_message")

    roundtrip = execution.get("roundtrip") or {}
    if isinstance(roundtrip, dict) and "passed" in roundtrip:
        execution_brief["roundtrip_passed"] = roundtrip.get("passed")
        _ref("execution.roundtrip_passed")

    # -- failed checks -------------------------------------------------------
    failed_checks = []
    for check in checks:
        if not isinstance(check, dict) or check.get("passed"):
            continue
        name = check.get("name")
        failed_checks.append(
            {
                "name": name,
                "expected": round_floats(check.get("expected")),
                "actual": round_floats(check.get("actual")),
                "tolerance": round_floats(check.get("tolerance")),
            }
        )
        _ref(f"failed_checks.{name}")

    # -- topology ------------------------------------------------------------
    cylinders = topology.get("cylinders") or []
    cylinder_entries = []
    for index, cylinder in enumerate(cylinders[:max_cylinders]):
        cylinder_entries.append(
            {
                "radius": round_floats(cylinder.get("radius")),
                "axis_direction": round_floats(cylinder.get("axis_direction")),
            }
        )
        _ref(f"topology.cylinders[{index}].radius")
        _ref(f"topology.cylinders[{index}].axis_direction")

    topology_brief = {
        "faces_by_surface_type": topology.get("faces_by_surface_type") or {},
        "cylinder_count": len(cylinders),
        "cylinders": cylinder_entries,
    }
    _ref("topology.faces_by_surface_type")
    _ref("topology.cylinder_count")

    return {
        "task_id": report.get("task_id"),
        "units": report.get("units"),
        "execution": execution_brief,
        "expected": expected,
        "actual": actual,
        "failed_checks": failed_checks,
        "topology": topology_brief,
        "evidence_refs": refs,
    }


def round_floats(obj: Any, ndigits: int = 6) -> Any:
    """Recursively round floats so reports are reproducible byte-for-byte."""
    if isinstance(obj, bool):
        return obj
    if isinstance(obj, float):
        return round(obj, ndigits) + 0.0  # normalise -0.0
    if isinstance(obj, dict):
        return {key: round_floats(value, ndigits) for key, value in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [round_floats(value, ndigits) for value in obj]
    return obj


def to_json(report: Dict[str, Any], *, indent: int = 2, ndigits: int = 6) -> str:
    """Serialise a report to JSON with normalised floats."""
    return json.dumps(
        round_floats(report, ndigits), indent=indent, ensure_ascii=False, allow_nan=False
    )


def save_report(report: Dict[str, Any], path: Any, *, indent: int = 2) -> Path:
    """Write a report to ``path`` as UTF-8 JSON and return the path."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(to_json(report, indent=indent), encoding="utf-8")
    return target


def load_report(path: Any) -> Dict[str, Any]:
    """Read a previously saved report."""
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))
