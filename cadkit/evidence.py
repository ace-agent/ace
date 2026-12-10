"""Standardised geometry evidence report: schema, normalisation, serialisation.

The report is the *only* channel through which the CAD kernel's facts reach the
Reflector. Every numeric field in it is produced by ``geometry_inspector`` /
``step_io``; this module never invents geometry values.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

__all__ = [
    "SCHEMA_VERSION",
    "make_report",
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
    return json.loads(Path(path).read_text(encoding="utf-8"))
