"""Deterministic spatial & semantic sanity audit comparing B-Rep against task text.

Catches gross mismatches that an unconstrained interactive request (only
``expected_solid_count: 1``) would otherwise silently pass — e.g. missing holes,
missing fillets/chamfers, missing curved surfaces, or a single block returned
for a multi-part assembly request.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional

__all__ = ["audit_geometry_against_task"]

_HOLE_RE = re.compile(
    r"\b(?:hole|holes|through[- ]?hole|blind[- ]?hole|bore|drill(?:ed)?)\b|通孔|盲孔|圆孔|钻孔|沉孔",
    re.IGNORECASE,
)
_FILLET_RE = re.compile(
    r"\b(?:fillet|fillets|filleted|round(?:ed)?\s+(?:edge|corner|corners|edges))\b|圆角|倒圆",
    re.IGNORECASE,
)
_CHAMFER_RE = re.compile(
    r"\b(?:chamfer|chamfers|chamfered|bevel(?:ed)?)\b|倒角|斜角",
    re.IGNORECASE,
)
_CURVED_RE = re.compile(
    r"\b(?:cylinder|cylindrical|disc|disk|drum|revolve|revolution|slot|slots|obround|stadium|arc|sphere|cone|torus|semicircular)\b"
    r"|圆柱|圆盘|圆筒|旋转|腰形|腰槽|长圆|跑道形|圆弧|弧面|球体|圆锥|半圆",
    re.IGNORECASE,
)
_MULTI_SOLID_RE = re.compile(
    r"\bassembl(?:y|ies)\b|\bmulti[- ]?(?:part|solid)\b|\bmultiple\s+(?:parts|solids|bodies|components)\b"
    r"|装配体|多零件|多个零件|多实体",
    re.IGNORECASE,
)


def _assembly_distances(step_path: Path, max_solids: int = 12) -> Optional[List[Dict[str, Any]]]:
    """Compute pairwise minimum distances between solids for multi-body STEP files."""
    try:
        from OCP.BRepExtrema import BRepExtrema_DistShapeShape
        from OCP.STEPControl import STEPControl_Reader
        from OCP.TopAbs import TopAbs_SOLID
        from OCP.TopExp import TopExp
        from OCP.TopTools import TopTools_IndexedMapOfShape
        from OCP.TopoDS import TopoDS

        reader = STEPControl_Reader()
        if int(reader.ReadFile(str(step_path))) != 1:
            return None
        reader.TransferRoots()
        shape = reader.OneShape()
        smap = TopTools_IndexedMapOfShape()
        TopExp.MapShapes_s(shape, TopAbs_SOLID, smap)
        n = smap.Extent()
        if n < 2:
            return None
        solids = [TopoDS.Solid_s(smap.FindKey(i)) for i in range(1, min(n, max_solids) + 1)]
        dists: List[Dict[str, Any]] = []
        for i in range(len(solids)):
            nearest = float("inf")
            for j in range(len(solids)):
                if i == j:
                    continue
                ext = BRepExtrema_DistShapeShape(solids[i], solids[j])
                ext.Perform()
                if ext.IsDone():
                    nearest = min(nearest, float(ext.Value()))
            if nearest < float("inf"):
                dists.append({"solid_index": i, "nearest_neighbor_mm": round(nearest, 3)})
        return dists
    except Exception:  # noqa: BLE001 - optional diagnostic
        return None


def audit_geometry_against_task(
    report_obj: Optional[Dict[str, Any]],
    instruction: str,
    *,
    step_path: Optional[Any] = None,
) -> Dict[str, Any]:
    """Compare measured B-Rep topology/shape facts against features requested in ``instruction``.

    Only emits ``major_issues`` when real measured metrics exist (so empty test
    mocks never trigger false positives).
    """
    report_obj = report_obj or {}
    shape = report_obj.get("shape") or {}
    topology = report_obj.get("topology") or {}
    text = str(instruction or "")

    major_issues: List[Dict[str, str]] = []
    warnings: List[Dict[str, str]] = []

    is_valid = shape.get("is_valid")
    solid_count = shape.get("solid_count")
    bbox = shape.get("bbox_size")
    volume = shape.get("volume")
    faces = topology.get("faces")
    surf_types = topology.get("faces_by_surface_type") or {}
    cylinders = topology.get("cylinders") or []

    has_real_geometry = (
        is_valid is not None
        and faces is not None
        and int(faces) > 0
    )

    cyl_face_count = int(surf_types.get("GeomAbs_Cylinder", 0))
    cone_face_count = int(surf_types.get("GeomAbs_Cone", 0))
    torus_face_count = int(surf_types.get("GeomAbs_Torus", 0))
    sphere_face_count = int(surf_types.get("GeomAbs_Sphere", 0))
    bspline_face_count = int(surf_types.get("GeomAbs_BSplineSurface", 0))
    total_curved = (
        cyl_face_count
        + cone_face_count
        + torus_face_count
        + sphere_face_count
        + bspline_face_count
    )
    concave_cyls = sum(1 for c in cylinders if isinstance(c, dict) and c.get("convexity") == "concave")

    if has_real_geometry:
        if is_valid is False:
            major_issues.append(
                {
                    "code": "invalid_brep",
                    "message": "B-Rep validity check failed (BRepCheck_Analyzer returned False).",
                }
            )

        if _HOLE_RE.search(text):
            if cylinders:
                if concave_cyls == 0:
                    major_issues.append(
                        {
                            "code": "missing_holes",
                            "message": "Instruction mentions holes, but 0 concave cylindrical faces (hole walls) were found.",
                        }
                    )
            elif cyl_face_count == 0:
                major_issues.append(
                    {
                        "code": "missing_holes",
                        "message": "Instruction mentions holes, but 0 cylindrical faces were found.",
                    }
                )

        if _FILLET_RE.search(text) and cyl_face_count == 0 and torus_face_count == 0:
            major_issues.append(
                {
                    "code": "missing_fillets",
                    "message": "Instruction mentions fillets/rounds, but 0 cylindrical or torus faces were found.",
                }
            )

        if _CHAMFER_RE.search(text) and int(faces) <= 6 and cone_face_count == 0:
            major_issues.append(
                {
                    "code": "missing_chamfer",
                    "message": f"Instruction mentions chamfers, but only {faces} faces and 0 conical faces exist.",
                }
            )

        if _CURVED_RE.search(text) and total_curved == 0:
            major_issues.append(
                {
                    "code": "missing_curved_features",
                    "message": "Instruction mentions curved/cylindrical/slot features, but 0 curved faces were found.",
                }
            )

        if _MULTI_SOLID_RE.search(text) and solid_count is not None and int(solid_count) < 2:
            major_issues.append(
                {
                    "code": "missing_multi_solid",
                    "message": f"Instruction requests a multi-part assembly, but only {solid_count} solid was produced.",
                }
            )

    neighbor_dists: Optional[List[Dict[str, Any]]] = None
    if (
        has_real_geometry
        and step_path is not None
        and solid_count is not None
        and int(solid_count) > 1
    ):
        sp = Path(step_path)
        if sp.exists():
            neighbor_dists = _assembly_distances(sp)
            if neighbor_dists:
                for item in neighbor_dists:
                    if item["nearest_neighbor_mm"] > 5.0:
                        warnings.append(
                            {
                                "code": "floating_solid",
                                "message": (
                                    f"Solid #{item['solid_index']} is {item['nearest_neighbor_mm']} mm "
                                    "away from its nearest neighbor (possible floating component)."
                                ),
                            }
                        )

    lines: List[str] = []
    if bbox and isinstance(bbox, (list, tuple)) and len(bbox) == 3:
        bx, by, bz = [round(float(v), 2) for v in bbox]
        lines.append(f"bbox={bx} × {by} × {bz} mm")
        smallest = min(v for v in (bx, by, bz) if v > 0) if any(v > 0 for v in (bx, by, bz)) else 1.0
        lines.append(f"ratios={bx/smallest:.2f}:{by/smallest:.2f}:{bz/smallest:.2f}")
    if volume is not None:
        lines.append(f"volume={round(float(volume), 2)} mm³")
    if solid_count is not None:
        lines.append(f"solids={solid_count}")
    if faces is not None:
        lines.append(f"faces={faces}")
    if surf_types:
        compact_surfs = ", ".join(
            f"{k.replace('GeomAbs_', '')}={v}" for k, v in sorted(surf_types.items())
        )
        lines.append(f"surfaces=({compact_surfs})")
    if cylinders:
        lines.append(f"cylinders={len(cylinders)} (concave_holes={concave_cyls})")

    summary_text = "; ".join(lines) if lines else "No geometry measurements available."
    if major_issues:
        summary_text += " | MAJOR_ISSUES: " + "; ".join(
            f"{i['code']}: {i['message']}" for i in major_issues
        )
    if warnings:
        summary_text += " | WARNINGS: " + "; ".join(
            f"{w['code']}: {w['message']}" for w in warnings
        )

    return {
        "has_real_geometry": has_real_geometry,
        "passed": not major_issues,
        "major_issues": major_issues,
        "warnings": warnings,
        "neighbor_distances_mm": neighbor_dists,
        "summary_text": summary_text,
    }
