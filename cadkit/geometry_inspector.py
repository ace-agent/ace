"""Deterministic geometry & topology inspection built on CadQuery/OCP.

All values in the returned report are computed by the CAD kernel
(BRepCheck, BRepGProp, Bnd_Box, TopExp/BRepAdaptor). Nothing here may be
guessed, hard-coded or filled in by an LLM.

Verified behaviour that shaped this module (see docs/BASELINE.md 3.1):
  * ``Workplane.val()`` on an empty workplane returns a ``Vector``, not ``None``.
  * ``Workplane.val()`` is a ``Solid`` for a plain box but a ``Compound``
    after ``fillet``/``hole``; never assume it is a Solid.
  * ``TopExp_Explorer`` visits each edge twice (once per adjacent face), so
    topology counts must go through ``TopExp.MapShapes_s``.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

import cadquery as cq
import OCP
from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepClass3d import BRepClass3d_SolidClassifier
from OCP.BRepGProp import BRepGProp
from OCP.BRepTools import BRepTools
from OCP.Bnd import Bnd_Box
from OCP.GProp import GProp_GProps
from OCP.TopAbs import (
    TopAbs_EDGE,
    TopAbs_FACE,
    TopAbs_IN,
    TopAbs_REVERSED,
    TopAbs_SHELL,
    TopAbs_SOLID,
    TopAbs_VERTEX,
)
from OCP.TopExp import TopExp, TopExp_Explorer
from OCP.TopTools import TopTools_IndexedMapOfShape
from OCP.TopoDS import TopoDS
from OCP.gp import gp_Pnt, gp_Vec

__all__ = [
    "inspect",
    "inspect_shape",
    "inspect_workplane",
    "kernels",
    "coerce_shape",
    "is_empty_workplane",
    "TOPOLOGY_TYPES",
]

# Topology kinds recorded in the report.
TOPOLOGY_TYPES = {
    "solids": TopAbs_SOLID,
    "shells": TopAbs_SHELL,
    "faces": TopAbs_FACE,
    "edges": TopAbs_EDGE,
    "vertices": TopAbs_VERTEX,
}


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def kernels() -> Dict[str, str]:
    """Return the CAD kernel versions that produced a report."""
    return {
        "cadquery": getattr(cq, "__version__", "unknown"),
        "ocp": getattr(OCP, "__version__", "unknown"),
    }


def is_empty_workplane(wp: Any) -> bool:
    """True when a Workplane has no built geometry."""
    return len(getattr(wp, "objects", None) or []) == 0


def coerce_shape(obj: Any) -> Optional[TopoDS.Shape]:
    """Convert a supported object to an OCP shape.

    Accepts ``cadquery.Workplane`` (returns ``None`` when empty),
    ``cadquery.Shape`` and raw ``TopoDS_Shape`` instances.

    Raises:
        TypeError: for unsupported inputs (``None``, ``Vector``, scalars ...).
    """
    if obj is None:
        raise TypeError("cannot inspect None: expected a Workplane, Shape or TopoDS shape")

    if isinstance(obj, cq.Workplane):
        if is_empty_workplane(obj):
            return None
        return coerce_shape(obj.val())

    # cadquery.Shape (Box, Workplane-built solids, Compound, ...)
    wrapped = getattr(obj, "wrapped", None)
    if wrapped is not None:
        return wrapped

    # raw OCP TopoDS shape
    if hasattr(obj, "ShapeType") and hasattr(obj, "IsNull"):
        return obj

    raise TypeError(
        f"unsupported object for inspection: {type(obj).__name__} "
        "(expected cadquery.Workplane, cadquery.Shape or TopoDS_Shape)"
    )


def _enum_name(value: Any) -> str:
    """``GeomAbs_SurfaceType.GeomAbs_Plane`` -> ``GeomAbs_Plane``."""
    text = str(value)
    if "." in text:
        text = text.rsplit(".", 1)[-1]
    return text


def _shape_type_name(shape: TopoDS.Shape) -> str:
    """``TopAbs_ShapeEnum.TopAbs_COMPOUND`` -> ``Compound``."""
    raw = _enum_name(shape.ShapeType())
    if raw.startswith("TopAbs_"):
        raw = raw[len("TopAbs_"):]
    if raw == "COMPSOLID":
        return "CompSolid"
    return raw.capitalize()


def _counts(shape: TopoDS.Shape) -> Dict[str, int]:
    """Deduplicated topology counts (explorer double-counts edges)."""
    out: Dict[str, int] = {}
    for name, kind in TOPOLOGY_TYPES.items():
        mapping = TopTools_IndexedMapOfShape()
        TopExp.MapShapes_s(shape, kind, mapping)
        out[name] = mapping.Extent()
    return out


def _surface_histogram(shape: TopoDS.Shape) -> Dict[str, int]:
    hist: Dict[str, int] = {}
    mapping = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(shape, TopAbs_FACE, mapping)
    for index in range(1, mapping.Extent() + 1):
        face = TopoDS.Face_s(mapping.FindKey(index))
        name = _enum_name(BRepAdaptor_Surface(face).GetType())
        hist[name] = hist.get(name, 0) + 1
    return hist


def _curve_histogram(shape: TopoDS.Shape) -> Dict[str, int]:
    hist: Dict[str, int] = {}
    mapping = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(shape, TopAbs_EDGE, mapping)
    for index in range(1, mapping.Extent() + 1):
        edge = TopoDS.Edge_s(mapping.FindKey(index))
        name = _enum_name(BRepAdaptor_Curve(edge).GetType())
        hist[name] = hist.get(name, 0) + 1
    return hist


def _cylinders(shape: TopoDS.Shape) -> List[Dict[str, Any]]:
    """Describe every cylindrical face: radius, axis, axial span, convexity.

    This is kernel-derived evidence for hole/boss/fillet checks, not a feature
    recogniser. Two facts matter for Level 3 grading:

    * ``axial_min`` / ``axial_max`` - the face's extent projected on its axis,
      which distinguishes a through hole from a blind one;
    * ``convexity`` - ``concave`` when the face normal points towards the axis
      (a hole wall), ``convex`` when it points away (a fillet or a boss).
      Radius alone cannot tell them apart: a 3 mm fillet and a 6 mm hole both
      produce radius-3 cylindrical faces.
    """
    out: List[Dict[str, Any]] = []
    mapping = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(shape, TopAbs_FACE, mapping)
    for index in range(1, mapping.Extent() + 1):
        face = TopoDS.Face_s(mapping.FindKey(index))
        adaptor = BRepAdaptor_Surface(face)
        if _enum_name(adaptor.GetType()) != "GeomAbs_Cylinder":
            continue
        cylinder = adaptor.Cylinder()
        axis = cylinder.Axis()
        direction = axis.Direction()
        location = axis.Location()
        axis_dir = [float(direction.X()), float(direction.Y()), float(direction.Z())]
        axis_loc = [float(location.X()), float(location.Y()), float(location.Z())]

        axial_values = _axial_extent(face, axis_dir)
        out.append(
            {
                "radius": float(cylinder.Radius()),
                "axis_direction": axis_dir,
                "axis_location": axis_loc,
                "axial_min": axial_values[0],
                "axial_max": axial_values[1],
                "convexity": _cylindrical_convexity(face, adaptor, axis_loc, axis_dir),
            }
        )

    # A hole is "through" when the axis is outside the material at both ends of
    # the face. Point classification is more reliable than comparing against the
    # global bounding box: a hole through a thin region of a stepped part can
    # reach both ends without touching the part's overall bbox.
    classifiers = _solid_classifiers(shape)
    if classifiers:
        for cylinder in out:
            cylinder["is_through"] = _through_by_classification(cylinder, classifiers)
    return out


def _solid_classifiers(shape: TopoDS.Shape) -> List[Any]:
    """One point classifier per solid (compound-safe)."""
    classifiers: List[Any] = []
    mapping = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(shape, TopAbs_SOLID, mapping)
    for index in range(1, mapping.Extent() + 1):
        try:
            classifiers.append(BRepClass3d_SolidClassifier(TopoDS.Solid_s(mapping.FindKey(index))))
        except Exception:  # pragma: no cover - defensive
            continue
    return classifiers


def _point_inside(classifiers: List[Any], point: gp_Pnt) -> Optional[bool]:
    for classifier in classifiers:
        try:
            classifier.Perform(point, 1e-6)
            if classifier.State() == TopAbs_IN:
                return True
        except Exception:  # pragma: no cover - defensive
            return None
    return False


def _through_by_classification(
    cylinder: Dict[str, Any], classifiers: List[Any], probe: float = 0.2
) -> Optional[bool]:
    axial_min = cylinder.get("axial_min")
    axial_max = cylinder.get("axial_max")
    if axial_min is None or axial_max is None:
        return None

    axis_dir = cylinder["axis_direction"]
    location = cylinder["axis_location"]
    base_t = (
        location[0] * axis_dir[0] + location[1] * axis_dir[1] + location[2] * axis_dir[2]
    )

    def _point_at(t: float) -> gp_Pnt:
        return gp_Pnt(
            location[0] + (t - base_t) * axis_dir[0],
            location[1] + (t - base_t) * axis_dir[1],
            location[2] + (t - base_t) * axis_dir[2],
        )

    low = _point_inside(classifiers, _point_at(axial_min - probe))
    high = _point_inside(classifiers, _point_at(axial_max + probe))
    if low is None or high is None:
        return None
    return (low is False) and (high is False)


def _axial_extent(face: TopoDS.Shape, axis_dir: List[float]) -> List[Optional[float]]:
    """Project the face's vertices on the axis direction (global origin).

    Absolute projections (not relative to the axis location) so that several
    coaxial cylindrical faces - e.g. a counterbore - can be merged to decide
    whether the hole goes through the part.
    """
    projections: List[float] = []
    explorer = TopExp_Explorer(face, TopAbs_VERTEX)
    while explorer.More():
        point = BRep_Tool.Pnt_s(TopoDS.Vertex_s(explorer.Current()))
        projections.append(
            point.X() * axis_dir[0] + point.Y() * axis_dir[1] + point.Z() * axis_dir[2]
        )
        explorer.Next()
    if not projections:
        return [None, None]
    return [float(min(projections)), float(max(projections))]


def _cylindrical_convexity(
    face: TopoDS.Shape,
    adaptor: BRepAdaptor_Surface,
    axis_loc: List[float],
    axis_dir: List[float],
) -> str:
    """``concave`` for a hole wall (normal towards axis), else ``convex``.

    Uses the surface normal at the middle of the face's UV domain. If anything
    fails the face is reported as ``unknown`` instead of guessing.
    """
    try:
        u1, u2, v1, v2 = BRepTools.UVBounds_s(face)
        u_mid = (u1 + u2) / 2.0
        v_mid = (v1 + v2) / 2.0
        point = adaptor.Value(u_mid, v_mid)

        # radial direction from the axis to the surface point
        offset = gp_Vec(gp_Pnt(*axis_loc), point)
        axis_vec = gp_Vec(*axis_dir)
        radial = offset.Subtracted(axis_vec.Multiplied(offset.Dot(axis_vec)))

        du = adaptor.DN(u_mid, v_mid, 1, 0)
        dv = adaptor.DN(u_mid, v_mid, 0, 1)
        normal = du.Crossed(dv)
        if normal.Magnitude() < 1e-12 or radial.Magnitude() < 1e-12:
            return "unknown"

        sign = normal.Dot(radial)
        if face.Orientation() == TopAbs_REVERSED:
            sign = -sign
        return "concave" if sign < 0 else "convex"
    except Exception:  # pragma: no cover - defensive, kernel edge cases
        return "unknown"


def _planes(shape: TopoDS.Shape) -> List[Dict[str, Any]]:
    """Planar faces as oriented planes: unit normal, signed offset, area.

    A plane is ``n . p = d`` with ``n`` pointing out of the material, so two
    opposing faces satisfy ``n_j = -n_i`` and their distance is ``|d_i + d_j|``.
    """
    out: List[Dict[str, Any]] = []
    mapping = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(shape, TopAbs_FACE, mapping)
    for index in range(1, mapping.Extent() + 1):
        face = TopoDS.Face_s(mapping.FindKey(index))
        adaptor = BRepAdaptor_Surface(face)
        if _enum_name(adaptor.GetType()) != "GeomAbs_Plane":
            continue
        try:
            u1, u2, v1, v2 = BRepTools.UVBounds_s(face)
            point = adaptor.Value((u1 + u2) / 2.0, (v1 + v2) / 2.0)
            du = adaptor.DN((u1 + u2) / 2.0, (v1 + v2) / 2.0, 1, 0)
            dv = adaptor.DN((u1 + u2) / 2.0, (v1 + v2) / 2.0, 0, 1)
            normal = du.Crossed(dv)
            if normal.Magnitude() < 1e-12:
                continue
            normal.Normalize()
            if face.Orientation() == TopAbs_REVERSED:
                normal.Reverse()
            d = (
                normal.X() * point.X()
                + normal.Y() * point.Y()
                + normal.Z() * point.Z()
            )
        except Exception:  # pragma: no cover - defensive
            continue

        props = GProp_GProps()
        BRepGProp.SurfaceProperties_s(face, props)
        out.append(
            {
                "normal": [float(normal.X()), float(normal.Y()), float(normal.Z())],
                "offset": float(d),
                "area": float(props.Mass()),
            }
        )
    return out


def _mass_properties(shape: TopoDS.Shape) -> Dict[str, Any]:
    volume_props = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, volume_props)
    volume = float(volume_props.Mass())

    surface_props = GProp_GProps()
    BRepGProp.SurfaceProperties_s(shape, surface_props)
    area = float(surface_props.Mass())

    centroid: Optional[List[float]] = None
    if volume > 0.0:
        centre = volume_props.CentreOfMass()
        centroid = [float(centre.X()), float(centre.Y()), float(centre.Z())]

    return {"volume": volume, "area": area, "centroid": centroid}


def _bbox(shape: TopoDS.Shape) -> Optional[Dict[str, List[float]]]:
    box = Bnd_Box()
    try:
        BRepBndLib.AddOptimal_s(shape, box, False, False)
    except (AttributeError, TypeError):  # pragma: no cover - older OCP builds
        BRepBndLib.Add_s(shape, box, True)
    if box.IsVoid():
        return None
    xmin, ymin, zmin, xmax, ymax, zmax = box.Get()
    return {
        "x": [float(xmin), float(xmax)],
        "y": [float(ymin), float(ymax)],
        "z": [float(zmin), float(zmax)],
    }


def _empty_report(units: str) -> Dict[str, Any]:
    return {
        "units": units,
        "kernel": kernels(),
        "shape": {
            "is_null": True,
            "is_valid": False,
            "shape_type": None,
            "solid_count": 0,
            "shell_count": 0,
            "volume": 0.0,
            "area": 0.0,
            "centroid": None,
            "bbox": None,
            "bbox_size": None,
        },
        "topology": {
            "faces": 0,
            "edges": 0,
            "vertices": 0,
            "faces_by_surface_type": {},
            "edges_by_curve_type": {},
            "cylinders": [],
            "planes": [],
        },
    }


def _build_report(shape: TopoDS.Shape, units: str) -> Dict[str, Any]:
    counts = _counts(shape)
    props = _mass_properties(shape)
    bbox = _bbox(shape)
    bbox_size = None
    if bbox is not None:
        bbox_size = [
            bbox["x"][1] - bbox["x"][0],
            bbox["y"][1] - bbox["y"][0],
            bbox["z"][1] - bbox["z"][0],
        ]

    return {
        "units": units,
        "kernel": kernels(),
        "shape": {
            "is_null": bool(shape.IsNull()),
            "is_valid": bool(BRepCheck_Analyzer(shape).IsValid()),
            "shape_type": _shape_type_name(shape),
            "solid_count": counts["solids"],
            "shell_count": counts["shells"],
            "volume": props["volume"],
            "area": props["area"],
            "centroid": props["centroid"],
            "bbox": bbox,
            "bbox_size": bbox_size,
        },
        "topology": {
            "faces": counts["faces"],
            "edges": counts["edges"],
            "vertices": counts["vertices"],
            "faces_by_surface_type": _surface_histogram(shape),
            "edges_by_curve_type": _curve_histogram(shape),
            "cylinders": _cylinders(shape),
            "planes": _planes(shape),
        },
    }


# ---------------------------------------------------------------------------
# public API
# ---------------------------------------------------------------------------
def inspect_shape(shape: Any, *, units: str = "mm") -> Dict[str, Any]:
    """Inspect a shape (OCP TopoDS or ``cadquery.Shape``).

    Raises:
        TypeError: when the object cannot be interpreted as a shape.
    """
    topods = coerce_shape(shape)
    if topods is None:
        raise TypeError("cannot inspect an empty Workplane with inspect_shape; "
                        "use inspect_workplane instead")
    return _build_report(topods, units)


def inspect_workplane(wp: Any, *, units: str = "mm") -> Dict[str, Any]:
    """Inspect a ``cadquery.Workplane``, reporting ``is_null`` when empty."""
    shape = coerce_shape(wp)
    if shape is None:
        return _empty_report(units)
    return _build_report(shape, units)


def inspect(obj: Any, *, units: str = "mm") -> Dict[str, Any]:
    """Inspect either a ``Workplane`` or a shape, dispatching on the input type."""
    if isinstance(obj, cq.Workplane):
        return inspect_workplane(obj, units=units)
    return inspect_shape(obj, units=units)
