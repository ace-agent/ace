"""Headless 6-view orthographic + isometric renderer for STEP / OCCT shapes.

Used by the closed-loop pipeline and optional VLM visual critic so that
complex multi-part assemblies and curved geometry can be inspected visually
without launching a desktop CAD app or external browser.
"""

from __future__ import annotations

import math
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

__all__ = ["render_multiview_png"]

_DEFAULT_PALETTE: Tuple[Tuple[float, float, float], ...] = (
    (0.22, 0.56, 0.85),  # blue
    (0.88, 0.44, 0.18),  # orange
    (0.25, 0.72, 0.40),  # green
    (0.82, 0.24, 0.36),  # red
    (0.62, 0.38, 0.82),  # purple
    (0.90, 0.74, 0.18),  # gold
    (0.18, 0.74, 0.78),  # cyan
    (0.55, 0.58, 0.62),  # slate
)

_VIEWS: Tuple[Tuple[float, float, str], ...] = (
    (25, -55, "Iso Front-Right"),
    (25, 125, "Iso Back-Left"),
    (-20, -45, "Iso Bottom-Front"),
    (0, -90, "Front (XZ)"),
    (0, 0, "Right (YZ)"),
    (90, -90, "Top (XY)"),
)


def _extract_solids(step_or_shape: Any) -> List[Tuple[str, Any]]:
    from OCP.STEPCAFControl import STEPCAFControl_Reader
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDataStd import TDataStd_Name
    from OCP.TDocStd import TDocStd_Document
    from OCP.TDF import TDF_Label, TDF_LabelSequence
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.TopExp import TopExp
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopTools import TopTools_IndexedMapOfShape
    from OCP.TopoDS import TopoDS
    from OCP.XCAFDoc import XCAFDoc_DocumentTool

    if isinstance(step_or_shape, (str, Path)):
        step_path = Path(step_or_shape)
        if not step_path.exists():
            raise FileNotFoundError(f"STEP file not found: {step_path}")
        doc = TDocStd_Document(TCollection_ExtendedString("MDTV-XCAF"))
        reader = STEPCAFControl_Reader()
        reader.SetNameMode(True)
        status = reader.ReadFile(str(step_path))
        if int(status) != 1:
            # Fallback to plain STEPControl_Reader
            from OCP.STEPControl import STEPControl_Reader

            plain = STEPControl_Reader()
            if int(plain.ReadFile(str(step_path))) != 1:
                raise RuntimeError(f"Failed to read STEP file: {step_path}")
            plain.TransferRoots()
            sh = plain.OneShape()
            smap = TopTools_IndexedMapOfShape()
            TopExp.MapShapes_s(sh, TopAbs_SOLID, smap)
            if smap.Extent() > 0:
                return [
                    (f"Solid {i}", TopoDS.Solid_s(smap.FindKey(i)))
                    for i in range(1, smap.Extent() + 1)
                ]
            return [("Part", sh)]

        reader.Transfer(doc)
        shape_tool = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())

        def _label_name(label: TDF_Label) -> str:
            attr = TDataStd_Name()
            if label.FindAttribute(TDataStd_Name.GetID_s(), attr):
                return attr.Get().ToExtString()
            return ""

        parts: List[Tuple[str, Any]] = []

        def _collect(label: TDF_Label, loc: TopLoc_Location, prefix: str) -> None:
            name = _label_name(label)
            full_name = f"{prefix}/{name}" if prefix and name else (prefix or name)
            if shape_tool.IsReference_s(label):
                ref_label = TDF_Label()
                shape_tool.GetReferredShape_s(label, ref_label)
                _collect(ref_label, loc.Multiplied(shape_tool.GetLocation_s(label)), full_name)
            elif shape_tool.IsAssembly_s(label):
                comps = TDF_LabelSequence()
                shape_tool.GetComponents_s(label, comps)
                for i in range(1, comps.Length() + 1):
                    _collect(comps.Value(i), loc, full_name)
            else:
                sh = shape_tool.GetShape_s(label)
                if sh.IsNull():
                    return
                sh = sh.Moved(loc)
                smap = TopTools_IndexedMapOfShape()
                TopExp.MapShapes_s(sh, TopAbs_SOLID, smap)
                if smap.Extent() > 0:
                    for i in range(1, smap.Extent() + 1):
                        solid = TopoDS.Solid_s(smap.FindKey(i))
                        label_text = full_name or f"Solid {len(parts) + 1}"
                        if smap.Extent() > 1:
                            label_text = f"{label_text}#{i}"
                        parts.append((label_text, solid))
                else:
                    parts.append((full_name or f"Part {len(parts) + 1}", sh))

        free_labels = TDF_LabelSequence()
        shape_tool.GetFreeShapes(free_labels)
        for i in range(1, free_labels.Length() + 1):
            _collect(free_labels.Value(i), TopLoc_Location(), "")
        return parts

    # Workplane or CadQuery Shape or raw TopoDS_Shape
    shape = step_or_shape
    if hasattr(shape, "val") and callable(shape.val):
        shape = shape.val()
    if hasattr(shape, "wrapped"):
        shape = shape.wrapped
    smap = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(shape, TopAbs_SOLID, smap)
    if smap.Extent() > 0:
        return [
            (f"Solid {i}", TopoDS.Solid_s(smap.FindKey(i)))
            for i in range(1, smap.Extent() + 1)
        ]
    return [("Part", shape)]


def _tessellate_shape(shape: Any) -> np.ndarray:
    from OCP.BRep import BRep_Tool
    from OCP.BRepBndLib import BRepBndLib
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.Bnd import Bnd_Box
    from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED
    from OCP.TopExp import TopExp
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopTools import TopTools_IndexedMapOfShape
    from OCP.TopoDS import TopoDS

    box = Bnd_Box()
    try:
        BRepBndLib.AddOptimal_s(shape, box, False, False)
        xmin, ymin, zmin, xmax, ymax, zmax = box.Get()
        span = max(xmax - xmin, ymax - ymin, zmax - zmin)
        if not math.isfinite(span) or span <= 0 or span > 1e6:
            span = 100.0
    except Exception:  # noqa: BLE001
        span = 100.0

    deflection = max(span / 80.0, 0.08)
    BRepMesh_IncrementalMesh(shape, deflection, False, 0.5, True)

    tris: List[List[List[float]]] = []
    fmap = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(shape, TopAbs_FACE, fmap)
    for k in range(1, fmap.Extent() + 1):
        face = TopoDS.Face_s(fmap.FindKey(k))
        loc = TopLoc_Location()
        tri = BRep_Tool.Triangulation_s(face, loc)
        if tri is None:
            continue
        trsf = loc.Transformation()
        rev = face.Orientation() == TopAbs_REVERSED
        for t in range(1, tri.NbTriangles() + 1):
            i1, i2, i3 = tri.Triangle(t).Get()
            if rev:
                i2, i3 = i3, i2
            p1 = tri.Node(i1).Transformed(trsf)
            p2 = tri.Node(i2).Transformed(trsf)
            p3 = tri.Node(i3).Transformed(trsf)
            tris.append(
                [
                    [p1.X(), p1.Y(), p1.Z()],
                    [p2.X(), p2.Y(), p2.Z()],
                    [p3.X(), p3.Y(), p3.Z()],
                ]
            )
    return np.array(tris, dtype=np.float32) if tris else np.zeros((0, 3, 3), dtype=np.float32)


def render_multiview_png(
    step_or_shape: Any,
    out_path: Any,
    *,
    title: str = "",
    dpi: int = 110,
) -> Dict[str, Any]:
    """Render a 6-view PNG of a STEP file or OCCT/CadQuery shape.

    Never raises: returns ``{"success": bool, "path": str, ...}``.
    """
    target = Path(out_path)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        if not os.environ.get("MPLCONFIGDIR"):
            mpl_dir = target.parent / ".mpl"
            mpl_dir.mkdir(parents=True, exist_ok=True)
            os.environ["MPLCONFIGDIR"] = str(mpl_dir)

        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.patches import Patch
        from mpl_toolkits.mplot3d.art3d import Poly3DCollection

        parts = _extract_solids(step_or_shape)
        meshes: List[Tuple[str, np.ndarray, Tuple[float, float, float]]] = []
        all_pts: List[np.ndarray] = []

        for idx, (name, shape) in enumerate(parts):
            tris = _tessellate_shape(shape)
            if len(tris) == 0:
                continue
            color = _DEFAULT_PALETTE[idx % len(_DEFAULT_PALETTE)]
            meshes.append((name, tris, color))
            all_pts.append(tris.reshape(-1, 3))

        if not meshes or not all_pts:
            return {
                "success": False,
                "path": str(target),
                "solid_count": len(parts),
                "error": "no triangles produced from shape",
            }

        pts = np.vstack(all_pts)
        mn = pts.min(axis=0)
        mx = pts.max(axis=0)
        mid = (mn + mx) / 2.0
        half = float(max(mx - mn)) / 2.0 * 1.06
        if half <= 0:
            half = 1.0
        size = mx - mn

        fig = plt.figure(figsize=(15, 10), dpi=dpi)
        for idx, (elev, azim, label) in enumerate(_VIEWS, 1):
            ax = fig.add_subplot(2, 3, idx, projection="3d")
            e_rad = math.radians(elev + 20)
            a_rad = math.radians(azim - 25)
            light = np.array(
                [
                    math.cos(e_rad) * math.cos(a_rad),
                    math.cos(e_rad) * math.sin(a_rad),
                    math.sin(e_rad),
                ],
                dtype=np.float32,
            )
            for _name, tris, color in meshes:
                v0, v1, v2 = tris[:, 0], tris[:, 1], tris[:, 2]
                normals = np.cross(v1 - v0, v2 - v0)
                norms = np.linalg.norm(normals, axis=1, keepdims=True) + 1e-9
                normals = normals / norms
                intensity = 0.35 + 0.65 * np.clip(np.abs(normals @ light), 0.0, 1.0)
                rgb = np.clip(np.array(color, dtype=np.float32)[None, :] * intensity[:, None], 0.0, 1.0)
                poly = Poly3DCollection(
                    tris, facecolors=rgb, edgecolors="none", linewidths=0.0, alpha=1.0
                )
                ax.add_collection3d(poly)

            ax.set_xlim(mid[0] - half, mid[0] + half)
            ax.set_ylim(mid[1] - half, mid[1] + half)
            ax.set_zlim(mid[2] - half, mid[2] + half)
            ax.view_init(elev=elev, azim=azim)
            ax.set_xlabel("X (mm)", fontsize=8)
            ax.set_ylabel("Y (mm)", fontsize=8)
            ax.set_zlabel("Z (mm)", fontsize=8)
            ax.tick_params(labelsize=6)
            ax.set_title(label, fontsize=10)
            try:
                ax.set_box_aspect([1, 1, 1])
            except Exception:  # noqa: BLE001
                pass

        summary_title = (
            f"{title} | " if title else ""
        ) + f"{len(parts)} solid(s) | bbox {size[0]:.1f} × {size[1]:.1f} × {size[2]:.1f} mm"
        fig.suptitle(summary_title, fontsize=12)

        if len(meshes) > 1:
            handles = [
                Patch(facecolor=col, label=f"[{i}] {name[:28]}")
                for i, (name, _tris, col) in enumerate(meshes[:12])
            ]
            fig.legend(
                handles=handles,
                loc="lower center",
                ncol=min(len(handles), 4),
                fontsize=8,
            )
            plt.tight_layout(rect=[0, 0.06, 1, 0.96])
        else:
            plt.tight_layout(rect=[0, 0, 1, 0.96])

        fig.savefig(str(target))
        plt.close(fig)

        return {
            "success": target.exists() and target.stat().st_size > 0,
            "path": str(target),
            "solid_count": len(parts),
            "bbox_size_mm": [round(float(x), 3) for x in size],
            "views": [v[2] for v in _VIEWS],
        }
    except Exception as exc:  # noqa: BLE001 - preview rendering must never crash the pipeline
        return {
            "success": False,
            "path": str(target),
            "error": f"{type(exc).__name__}: {exc}",
        }
