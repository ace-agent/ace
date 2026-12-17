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
    "hole_entries",
    "hole_axis_count",
    "surface_area",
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


def hole_entries(report: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Concave cylinders merged per axis line (construction-invariant holes).

    OCCT may split one cylindrical hole into two half-cylinder faces depending on
    how the boolean was built (e.g. several profiles extruded as one cutter).
    Counting *faces* would then report two holes and reject a geometrically
    correct program, so holes are counted per **axis line + radius**.
    """
    groups: Dict[Any, Dict[str, Any]] = {}
    for cylinder in concave_cylinders(report):
        key = (_axis_key(report, cylinder), round(2.0 * float(cylinder["radius"]), 3))
        entry = groups.get(key)
        if entry is None:
            groups[key] = {
                "diameter": round(2.0 * float(cylinder["radius"]), 6),
                "position": canonical_position(
                    report, cylinder["axis_location"], cylinder["axis_direction"]
                ),
                "through": bool(cylinder.get("is_through")),
            }
        else:
            entry["through"] = entry["through"] and bool(cylinder.get("is_through"))
    return list(groups.values())


def hole_axis_count(report: Dict[str, Any]) -> int:
    """Number of distinct cylindrical axis lines, convex or concave."""
    keys = set()
    for cylinder in (report.get("topology") or {}).get("cylinders") or []:
        keys.add(_axis_key(report, cylinder))
    return len(keys)


def derive_hole_spec(
    report: Dict[str, Any],
    *,
    tolerance: float = 0.05,
    radius_tolerance: float = 0.01,
    diameter_tolerance: float = 0.05,
) -> Optional[Dict[str, Any]]:
    """Build the ``holes`` constraint that the reference geometry satisfies.

    Single diameter -> ``{"count", "diameter", "positions", "through"}``.
    Several diameters (counterbore, mixed holes) -> ``{"groups": [...]}``.
    """
    entries = hole_entries(report)
    if not entries:
        return None

    specs: List[Dict[str, Any]] = []
    for entry in entries:
        for spec in specs:
            if abs(spec["diameter"] - entry["diameter"]) <= radius_tolerance * 2:
                spec["count"] += 1
                spec["positions"].append(entry["position"])
                spec["through"] = spec["through"] and entry["through"]
                break
        else:
            specs.append(
                {
                    "diameter": entry["diameter"],
                    "count": 1,
                    "positions": [entry["position"]],
                    "through": entry["through"],
                }
            )

    for spec in specs:
        spec["positions"].sort()

    # The validator matches a measured hole to a group when
    # ``abs(hole_diameter - group_diameter) <= diameter_tolerance``.  Groups whose
    # diameters are closer than two tolerances would therefore both match the
    # same holes (seen with FutureCAD's near-equal arc/circle diameters).  Merge
    # such groups until their diameter windows no longer overlap; when the
    # merged holes mix through/blind, the through check is dropped for that
    # group (through=None) but count/positions are kept.
    merged = True
    while merged and len(specs) > 1:
        merged = False
        for i in range(len(specs)):
            for j in range(i + 1, len(specs)):
                if abs(specs[i]["diameter"] - specs[j]["diameter"]) <= 2 * diameter_tolerance:
                    first, second = specs[i], specs[j]
                    total = first["count"] + second["count"]
                    first["diameter"] = (
                        first["diameter"] * first["count"] + second["diameter"] * second["count"]
                    ) / total
                    first["count"] = total
                    first["positions"] = sorted(first["positions"] + second["positions"])
                    if first["through"] != second["through"]:
                        first["through"] = None
                    specs.pop(j)
                    merged = True
                    break
            if merged:
                break

    specs.sort(key=lambda spec: (-spec["count"], spec["diameter"]))
    if len(specs) == 1:
        spec = dict(specs[0])
        if spec.get("through") is None:
            spec.pop("through", None)
        spec["tolerance"] = tolerance
        return spec
    for spec in specs:
        if spec.get("through") is None:
            spec.pop("through", None)
    return {"groups": specs, "tolerance": tolerance}


def derive_topology_spec(report: Dict[str, Any]) -> Dict[str, int]:
    """Construction-invariant topology signature.

    Only the number of **cylindrical axis lines** is derived. Face counts are
    deliberately not used: the same solid can be represented with different face
    splits (a hole built inside one cutter profile may appear as two
    half-cylinders), which would reject valid alternative solutions. Area (added
    separately by ``derive_constraints_from_report``) provides the shape guard.
    """
    return {"cylinders": hole_axis_count(report)}


def surface_area(report: Dict[str, Any]) -> Optional[float]:
    area = (report.get("shape") or {}).get("area")
    return float(area) if isinstance(area, (int, float)) else None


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
    area = surface_area(report)
    if area is not None:
        constraints["area"] = {"target": round(area, 6), "rel_tolerance": 1e-5}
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
