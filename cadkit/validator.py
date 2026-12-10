"""Compare a geometry evidence report against declarative task constraints.

Deterministic only: every check is an exact or tolerance-based comparison of
kernel values, never a similarity judgement. Check entries share one shape
(``name / passed / expected / actual / tolerance``) so that Level 3 constraint
checks (hole position, distance to a reference face, ...) can be added in
Phase 3/4 without changing consumers.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

__all__ = ["validate", "DEFAULT_VOLUME_REL_TOLERANCE"]


DEFAULT_VOLUME_REL_TOLERANCE = 1e-6


def _check(
    name: str,
    passed: bool,
    expected: Any,
    actual: Any,
    tolerance: Optional[float] = None,
) -> Dict[str, Any]:
    return {
        "name": name,
        "passed": bool(passed),
        "expected": expected,
        "actual": actual,
        "tolerance": tolerance,
    }


def validate(report: Dict[str, Any], spec: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Validate a report against ``spec`` and return check-level results.

    Supported ``spec`` keys (all optional):

    ``require_non_null`` (bool, default True)
        the shape must not be empty.
    ``require_valid_shape`` (bool, default True)
        ``BRepCheck_Analyzer`` must accept the shape.
    ``expected_solid_count`` (int)
        exact number of solids.
    ``bbox_size`` (``{"x","y","z","tolerance"?}``)
        bounding-box edge lengths in report units.
    ``volume`` (``{"target", "rel_tolerance"?}``)
        absolute volume compared with a relative tolerance.

    Returns:
        ``{"passed": bool, "checks": [...], "failed_checks": [...]}``
    """
    spec = spec or {}
    shape = (report or {}).get("shape") or {}
    checks: List[Dict[str, Any]] = []

    if spec.get("require_non_null", True):
        is_null = shape.get("is_null", True)
        # Strings rather than booleans: "expected: False, actual: False" reads
        # ambiguously in a report that also contains pass/fail.
        checks.append(
            _check(
                "shape_not_null",
                is_null is False,
                "not_null",
                "null" if is_null else "not_null",
                0,
            )
        )

    if spec.get("require_valid_shape", True):
        is_valid = shape.get("is_valid", False)
        checks.append(
            _check("shape_valid", is_valid is True, True, is_valid, 0)
        )

    if "expected_solid_count" in spec:
        expected = int(spec["expected_solid_count"])
        actual = int(shape.get("solid_count", 0))
        checks.append(
            _check("expected_solid_count", actual == expected, expected, actual, 0)
        )

    bbox_spec = spec.get("bbox_size")
    if bbox_spec:
        tolerance = float(bbox_spec.get("tolerance", 0.0))
        actual_size = shape.get("bbox_size")
        for axis in ("x", "y", "z"):
            if axis not in bbox_spec:
                continue
            expected = float(bbox_spec[axis])
            if actual_size is None:
                checks.append(
                    _check(f"bbox_{axis}", False, expected, None, tolerance)
                )
                continue
            index = {"x": 0, "y": 1, "z": 2}[axis]
            actual = float(actual_size[index])
            checks.append(
                _check(
                    f"bbox_{axis}",
                    abs(actual - expected) <= tolerance,
                    expected,
                    actual,
                    tolerance,
                )
            )

    volume_spec = spec.get("volume")
    if volume_spec:
        expected = float(volume_spec["target"])
        rel_tolerance = float(
            volume_spec.get("rel_tolerance", DEFAULT_VOLUME_REL_TOLERANCE)
        )
        actual = float(shape.get("volume", 0.0))
        if expected == 0.0:
            passed = actual == 0.0
        else:
            passed = abs(actual - expected) / abs(expected) <= rel_tolerance
        checks.append(
            _check("volume", passed, expected, actual, rel_tolerance)
        )

    failed = [check["name"] for check in checks if not check["passed"]]
    return {"passed": not failed, "checks": checks, "failed_checks": failed}
