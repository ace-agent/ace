"""Compare a geometry evidence report against declarative task constraints.

Deterministic only: every check is an exact or tolerance-based comparison of
kernel values, never a similarity judgement. Check entries share one shape
(``name / passed / expected / actual / tolerance``) so that Level 3 constraint
checks (hole position, distance to a reference face, ...) can be added in
Phase 3/4 without changing consumers.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

from .features import (
    hole_axis_count,
    hole_entries,
    min_opposing_plane_distance,
)

__all__ = ["validate", "DEFAULT_VOLUME_REL_TOLERANCE"]


DEFAULT_VOLUME_REL_TOLERANCE = 1e-6
DEFAULT_HOLE_TOLERANCE = 0.1
DEFAULT_DIAMETER_TOLERANCE = 0.05
DEFAULT_AREA_REL_TOLERANCE = 1e-5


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

    holes_spec = spec.get("holes")
    if holes_spec:
        checks.extend(_check_holes(report, holes_spec))

    through_spec = spec.get("through_all")
    if isinstance(through_spec, bool):
        checks.append(
            _check_through_all(
                report, through_spec, float(spec.get("hole_tolerance", DEFAULT_HOLE_TOLERANCE))
            )
        )

    wall_spec = spec.get("wall_thickness")
    if wall_spec:
        checks.append(_check_wall_thickness(report, wall_spec))

    area_spec = spec.get("area")
    if area_spec:
        checks.append(_check_area(report, area_spec))

    topology_spec = spec.get("topology")
    if topology_spec:
        checks.extend(_check_topology(report, topology_spec))

    failed = [check["name"] for check in checks if not check["passed"]]
    return {"passed": not failed, "checks": checks, "failed_checks": failed}


# ---------------------------------------------------------------------------
# Level 3: feature-level checks
# ---------------------------------------------------------------------------
def _position_distance(left: Sequence[float], right: Sequence[float]) -> float:
    return sum((a - b) ** 2 for a, b in zip(left, right)) ** 0.5


def _match_positions(
    expected: Sequence[Sequence[float]],
    actual: Sequence[Sequence[float]],
    tolerance: float,
) -> tuple[bool, Optional[str]]:
    """Greedy nearest-neighbour matching of expected vs measured hole centres."""
    if len(expected) != len(actual):
        return False, f"{len(actual)} hole(s) measured, {len(expected)} expected"
    remaining = list(actual)
    for wanted in expected:
        if not remaining:
            return False, "not enough holes to match"
        best = min(remaining, key=lambda point: _position_distance(wanted, point))
        distance = _position_distance(wanted, best)
        if distance > tolerance:
            return False, f"nearest hole {best} is {distance:.3f} away (tolerance {tolerance})"
        remaining.remove(best)
    return True, None


def _hole_groups(spec: Dict[str, Any]) -> List[Dict[str, Any]]:
    groups = spec.get("groups")
    if isinstance(groups, list) and groups:
        return [group for group in groups if isinstance(group, dict)]
    return [spec]


def _check_holes(report: Dict[str, Any], spec: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Compare hole *axis lines* against the expected hole specification.

    Uses ``features.hole_entries`` (merged per axis + radius), so a hole whose
    cylindrical face was split by the boolean is still one hole.
    """
    tolerance = float(spec.get("tolerance", DEFAULT_HOLE_TOLERANCE))
    diameter_tolerance = float(spec.get("diameter_tolerance", DEFAULT_DIAMETER_TOLERANCE))
    measured = hole_entries(report)
    groups = _hole_groups(spec)
    multiple = len(groups) > 1
    checks: List[Dict[str, Any]] = []

    for index, group in enumerate(groups):
        prefix = f"holes[{index}]" if multiple else "holes"
        expected_diameter = float(group.get("diameter", 0.0))
        expected_count = int(group.get("count", 0))
        expected_positions = group.get("positions") or []
        expected_through = group.get("through")

        matching = [
            entry
            for entry in measured
            if abs(entry["diameter"] - expected_diameter) <= diameter_tolerance
        ]
        measured_diameters = sorted({entry["diameter"] for entry in measured})

        checks.append(
            _check(
                f"{prefix}.diameter",
                bool(matching) or expected_count == 0,
                expected_diameter,
                measured_diameters,
                diameter_tolerance,
            )
        )
        checks.append(
            _check(f"{prefix}.count", len(matching) == expected_count, expected_count, len(matching), 0)
        )

        actual_positions = [entry["position"] for entry in matching]
        if expected_positions:
            matched, reason = _match_positions(expected_positions, actual_positions, tolerance)
            checks.append(
                _check(f"{prefix}.positions", matched, expected_positions, actual_positions, tolerance)
            )
            if not matched:
                checks[-1]["note"] = reason
        else:
            checks.append(_check(f"{prefix}.positions", True, [], actual_positions, tolerance))

        if isinstance(expected_through, bool):
            flags = [entry["through"] for entry in matching]
            matched = bool(matching) and all(flag is expected_through for flag in flags)
            checks.append(
                _check(f"{prefix}.through", matched, expected_through, flags, tolerance)
            )

    return checks


def _check_through_all(report: Dict[str, Any], expected: bool, tolerance: float) -> Dict[str, Any]:
    entries = hole_entries(report)
    flags = [entry["through"] for entry in entries]
    passed = bool(entries) and all(flag is expected for flag in flags)
    return _check("through_all", passed, expected, flags, tolerance)


def _check_wall_thickness(report: Dict[str, Any], spec: Dict[str, Any]) -> Dict[str, Any]:
    expected = float(spec.get("target", 0.0))
    tolerance = float(spec.get("tolerance", DEFAULT_HOLE_TOLERANCE))
    measured = min_opposing_plane_distance(report)
    if measured is None:
        return _check("wall_thickness", False, expected, None, tolerance)
    return _check("wall_thickness", abs(measured - expected) <= tolerance, expected, measured, tolerance)


def _check_area(report: Dict[str, Any], spec: Dict[str, Any]) -> Dict[str, Any]:
    """Surface area is construction-invariant: same solid -> same area."""
    expected = float(spec.get("target", 0.0))
    rel_tolerance = float(spec.get("rel_tolerance", DEFAULT_AREA_REL_TOLERANCE))
    actual = (report.get("shape") or {}).get("area")
    if not isinstance(actual, (int, float)):
        return _check("area", False, expected, None, rel_tolerance)
    actual = float(actual)
    if expected == 0.0:
        passed = actual == 0.0
    else:
        passed = abs(actual - expected) / abs(expected) <= rel_tolerance
    return _check("area", passed, expected, actual, rel_tolerance)


def _check_topology(report: Dict[str, Any], spec: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Compare face / edge / vertex / cylinder counts with the reference shape.

    Cheap but sharp: a shape with the same volume and bounding box rarely has the
    same face count. ``tolerance`` defaults to 0 (exact) and can be relaxed when
    an alternative modelling route legitimately splits faces.
    """
    topology = report.get("topology") or {}
    tolerance = int(spec.get("tolerance", 0))
    actual = {
        "faces": int(topology.get("faces") or 0),
        "edges": int(topology.get("edges") or 0),
        "vertices": int(topology.get("vertices") or 0),
        # cylindrical *axis lines*, not faces: a boolean may split one hole into
        # two half-cylinders without changing the part.
        "cylinders": hole_axis_count(report),
    }

    checks: List[Dict[str, Any]] = []
    for key in ("faces", "edges", "vertices", "cylinders"):
        if key not in spec:
            continue
        expected = int(spec[key])
        measured = actual[key]
        checks.append(
            _check(
                f"topology.{key}",
                abs(measured - expected) <= tolerance,
                expected,
                measured,
                tolerance,
            )
        )
    return checks
