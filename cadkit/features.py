"""Feature-level derivation on top of the geometry inspection report.

Level 3 grading needs feature facts, not only global ones: a hole is not "a
cylindrical face", because a fillet also produces one. The classifier here uses
the two facts the inspector records per cylindrical face:

* ``convexity`` - ``concave`` means the surface normal points towards the axis
  (material outside, i.e. a hole wall); ``convex`` means it points away
  (a fillet or a boss);
* ``axial_min`` / ``axial_max`` - the face extent along its axis, which tells a
  through hole from a blind one when compared with the body extent.

Everything is deterministic; nothing here is inferred from the task text.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

__all__ = [
    "classify_cylinders",
    "derive_hole_spec",
    "derive_topology_spec",
    "derive_constraints_from_report",
    "body_extent_along",
    "min_opposing_plane_distance",
    "concave_cylinders",
    "canonical_position",
    "is_through",
]

_AXIS_EPS = 1e-6


def _dot(left: Sequence[float], right: Sequence[float]) -> float:
    return sum(a * b for a, b in zip(left, right))


def _norm(vector: Sequence[float]) -> float:
    return _dot(vector, vector) ** 0.5


def classify_cylinders(report: Dict[str, Any]) -> Dict[str, List[Dict[str, Any]]]:
    """Split cylindrical faces into holes / convex (fillets, bosses) / unknown."""
    topology = report.get("topology") or {}
    groups: Dict[str, List[Dict[str, Any]]] = {"concave": [], "convex": [], "unknown": []}
    for cylinder in topology.get("cylinders") or []:
        convexity = cylinder.get("convexity") or "unknown"
        groups.setdefault(convexity, groups["unknown"]).append(cylinder)
    return groups


def concave_cylinders(report: Dict[str, Any]) -> List[Dict[str, Any]]:
    return classify_cylinders(report)["concave"]


def body_extent_along(
    report: Dict[str, Any],
    axis: Sequence[float],
    origin: Sequence[float] = (0.0, 0.0, 0.0),
) -> Tuple[float, float]:
    """Body extent projected on ``axis``, measured from ``origin``."""
    bbox = (report.get("shape") or {}).get("bbox")
    if not bbox:
        return (0.0, 0.0)
    xs, ys, zs = bbox["x"], bbox["y"], bbox["z"]
    projections: List[float] = []
    for x in xs:
        for y in ys:
            for z in zs:
                projections.append(
                    (x - origin[0]) * axis[0]
                    + (y - origin[1]) * axis[1]
                    + (z - origin[2]) * axis[2]
                )
    return (min(projections), max(projections))


def canonical_position(
    report: Dict[str, Any],
    axis_location: Sequence[float],
    axis_direction: Sequence[float],
) -> List[float]:
    """A comparable point on the axis: the axis point closest to the bbox centre.

    For an axis-aligned hole the result is ``[x, y]``; otherwise the 3D point is
    returned, so two holes are compared by where their axes cross the part.
    """
    bbox = (report.get("shape") or {}).get("bbox")
    if not bbox:
        return list(axis_location)
    centre = [
        (bbox["x"][0] + bbox["x"][1]) / 2.0,
        (bbox["y"][0] + bbox["y"][1]) / 2.0,
        (bbox["z"][0] + bbox["z"][1]) / 2.0,
    ]
    direction_norm = _norm(axis_direction) or 1.0
    direction = [component / direction_norm for component in axis_direction]
    offset = [centre[i] - axis_location[i] for i in range(3)]
    t = _dot(offset, direction)
    point = [axis_location[i] + t * direction[i] for i in range(3)]

    if abs(abs(direction[2]) - 1.0) <= _AXIS_EPS:
        return [round(point[0], 6), round(point[1], 6)]
    return [round(component, 6) for component in point]


def _normalized(vector: Sequence[float]) -> List[float]:
    length = _norm(vector) or 1.0
    return [component / length for component in vector]


def _axis_key(report: Dict[str, Any], cylinder: Dict[str, Any]) -> Tuple[Tuple[float, ...], Tuple[float, ...]]:
    """Identity of the axis *line*: direction sign ignored, position canonicalised."""
    direction = _normalized(cylinder["axis_direction"])
    direction_key = tuple(round(abs(component), 3) for component in direction)
    position = tuple(canonical_position(report, cylinder["axis_location"], direction))
    return direction_key, position


def is_through(report: Dict[str, Any], cylinder: Dict[str, Any], tolerance: float = 0.05) -> Optional[bool]:
    """Whether the hole opens on both ends.

    The decision is made by the inspector with point classification against the
    solids (``cylinder["is_through"]``), because comparing the face extent with
    the *global* bounding box is wrong for stepped parts. ``tolerance`` is kept
    for API compatibility.
    """
    flag = cylinder.get("is_through")
    if flag is None:
        return None
    return bool(flag)


def derive_hole_spec(
    report: Dict[str, Any],
    *,
    tolerance: float = 0.05,
    radius_tolerance: float = 0.01,
) -> Optional[Dict[str, Any]]:
    """Build the ``holes`` constraint that the reference geometry satisfies.

    Single diameter -> ``{"count", "diameter", "positions", "through"}``.
    Several diameters (counterbore, mixed holes) -> ``{"groups": [...]}``.
    """
    holes = concave_cylinders(report)
    if not holes:
        return None

    groups: List[List[Dict[str, Any]]] = []
    for cylinder in holes:
        radius = float(cylinder["radius"])
        for group in groups:
            if abs(float(group[0]["radius"]) - radius) <= radius_tolerance:
                group.append(cylinder)
                break
        else:
            groups.append([cylinder])

    specs: List[Dict[str, Any]] = []
    for group in groups:
        radius = float(group[0]["radius"])
        positions = [
            canonical_position(report, c["axis_location"], c["axis_direction"]) for c in group
        ]
        positions.sort()
        through_flags = [is_through(report, c, tolerance) for c in group]
        through = all(flag is True for flag in through_flags) if all(
            flag is not None for flag in through_flags
        ) else None
        specs.append(
            {
                "diameter": round(radius * 2.0, 6),
                "count": len(group),
                "positions": positions,
                "through": through,
            }
        )

    specs.sort(key=lambda spec: (-spec["count"], spec["diameter"]))
    if len(specs) == 1:
        spec = dict(specs[0])
        spec["tolerance"] = tolerance
        return spec
    return {"groups": specs, "tolerance": tolerance}


def derive_topology_spec(report: Dict[str, Any]) -> Dict[str, int]:
    """Face and cylinder counts of the reference shape.

    These are an inexpensive guard against false positives: different shapes can
    share volume and bounding box, but they rarely share their face count.

    ``edges`` is deliberately **not** derived: edge counts are far more sensitive
    to harmless modelling differences (a chamfer adds several edges), which would
    reject valid alternative solutions. The validator still supports an explicit
    ``edges`` requirement when a task really needs it, and ``tolerance`` can
    relax any of the counts.
    """
    topology = report.get("topology") or {}
    return {
        "faces": int(topology.get("faces") or 0),
        "cylinders": len(topology.get("cylinders") or []),
    }


def derive_constraints_from_report(
    report: Dict[str, Any],
    *,
    include_wall_thickness: bool = False,
    include_topology: bool = True,
    tolerance: float = 0.05,
) -> Dict[str, Any]:
    """Constraints that can be derived deterministically from a measured shape."""
    constraints: Dict[str, Any] = {}
    holes = derive_hole_spec(report, tolerance=tolerance)
    if holes is not None:
        constraints["holes"] = holes
        if "groups" not in holes and holes.get("through") is True:
            constraints["through_all"] = True
    if include_topology:
        constraints["topology"] = derive_topology_spec(report)
    if include_wall_thickness:
        thickness = min_opposing_plane_distance(report)
        if thickness is not None:
            constraints["wall_thickness"] = {
                "target": round(thickness, 6),
                "tolerance": 0.05,
            }
    return constraints


def min_opposing_plane_distance(report: Dict[str, Any]) -> Optional[float]:
    """Smallest distance between two opposing parallel planar faces.

    Approximation: faces are treated as infinite planes with outward normals, so
    two faces satisfy ``n_j = -n_i`` and their distance is ``|d_i + d_j|``.
    Projection overlap is not checked - this is why the constraint is only
    derived for parts where it is meaningful (e.g. shelled bodies).
    """
    planes = (report.get("topology") or {}).get("planes") or []
    best: Optional[float] = None
    for index, first in enumerate(planes):
        normal_a = first["normal"]
        for second in planes[index + 1:]:
            normal_b = second["normal"]
            if _dot(normal_a, normal_b) > -0.999:
                continue
            distance = abs(float(first["offset"]) + float(second["offset"]))
            if distance < 1e-6:
                continue
            best = distance if best is None else min(best, distance)
    return best
