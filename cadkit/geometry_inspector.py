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
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepGProp import BRepGProp
from OCP.Bnd import Bnd_Box
from OCP.GProp import GProp_GProps
from OCP.TopAbs import (
    TopAbs_EDGE,
    TopAbs_FACE,
    TopAbs_SHELL,
    TopAbs_SOLID,
    TopAbs_VERTEX,
)
from OCP.TopExp import TopExp
from OCP.TopTools import TopTools_IndexedMapOfShape
from OCP.TopoDS import TopoDS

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
    """Describe every cylindrical face: radius, axis direction and axis point.

    This is kernel-derived evidence for hole/boss checks, not a hole detector:
    a through hole shows up as one cylindrical face with radius = d / 2.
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
        out.append(
            {
                "radius": float(cylinder.Radius()),
                "axis_direction": [
                    float(direction.X()),
                    float(direction.Y()),
                    float(direction.Z()),
                ],
                "axis_location": [
                    float(location.X()),
                    float(location.Y()),
                    float(location.Z()),
                ],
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
