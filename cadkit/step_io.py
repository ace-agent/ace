"""STEP export/import with explicit failure detection.

``cadquery.exporters.export`` does **not** raise when the STEP writer cannot
create the output file (verified locally, see docs/BASELINE.md 3.1). Callers
therefore must not treat "no exception" as "export succeeded". This module
checks existence, size and (optionally) re-imports the file.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional

import cadquery as cq

from .geometry_inspector import inspect

__all__ = ["export_step", "import_step", "roundtrip_check", "compare_reports"]


def export_step(
    shape_or_workplane: Any,
    path: Any,
    *,
    create_parents: bool = True,
) -> Dict[str, Any]:
    """Export a shape to STEP and report what actually landed on disk.

    Returns:
        ``{"success", "path", "size_bytes", "exists", "error"}``.
        ``success`` is True only when the file exists and is non-empty.
    """
    target = Path(path)
    result: Dict[str, Any] = {
        "success": False,
        "path": str(target),
        "size_bytes": None,
        "exists": False,
        "error": None,
    }

    try:
        if create_parents:
            target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            target.unlink()
        cq.exporters.export(shape_or_workplane, str(target))
    except Exception as exc:  # noqa: BLE001 - surfaced to the caller as evidence
        result["error"] = f"{type(exc).__name__}: {exc}"
        result["exists"] = target.exists()
        return result

    result["exists"] = target.exists()
    if not result["exists"]:
        result["error"] = "STEP writer produced no file (CadQuery does not raise on write failure)"
        return result

    result["size_bytes"] = target.stat().st_size
    if not result["size_bytes"]:
        result["error"] = "STEP file is empty"
        return result

    result["success"] = True
    return result


def import_step(path: Any) -> cq.Workplane:
    """Import a STEP file, raising a clear error when it is missing/empty."""
    target = Path(path)
    if not target.exists():
        raise FileNotFoundError(f"STEP file not found: {target}")
    if target.stat().st_size == 0:
        raise ValueError(f"STEP file is empty: {target}")
    return cq.importers.importStep(str(target))


def roundtrip_check(
    shape_or_workplane: Any,
    path: Any,
    *,
    volume_rel_tol: float = 1e-6,
    bbox_abs_tol: float = 1e-6,
) -> Dict[str, Any]:
    """Export -> re-import and compare the geometry before/after the round trip."""
    before = inspect(shape_or_workplane)
    export_result = export_step(shape_or_workplane, path)

    if not export_result["success"]:
        return {
            "passed": False,
            "export": export_result,
            "before": before,
            "after": None,
            "differences": None,
            "error": export_result["error"],
        }

    after = inspect(import_step(path))
    differences = compare_reports(before, after)
    passed = (
        differences["solid_count_equal"]
        and differences["volume_rel_error"] <= volume_rel_tol
        and differences["bbox_max_abs_error"] <= bbox_abs_tol
        and after["shape"]["is_valid"]
    )

    return {
        "passed": bool(passed),
        "export": export_result,
        "before": before,
        "after": after,
        "differences": differences,
        "error": None,
    }


def compare_reports(before: Dict[str, Any], after: Dict[str, Any]) -> Dict[str, Any]:
    """Compare two inspection reports (e.g. before export / after import)."""
    volume_before = before["shape"]["volume"]
    volume_after = after["shape"]["volume"]
    if volume_before:
        volume_rel_error = abs(volume_after - volume_before) / abs(volume_before)
    else:
        volume_rel_error = abs(volume_after - volume_before)

    bbox_before: Optional[list] = before["shape"]["bbox_size"]
    bbox_after: Optional[list] = after["shape"]["bbox_size"]
    if bbox_before is None or bbox_after is None:
        bbox_max_abs_error = float("inf")
    else:
        bbox_max_abs_error = max(abs(a - b) for a, b in zip(bbox_before, bbox_after))

    return {
        "solid_count_before": before["shape"]["solid_count"],
        "solid_count_after": after["shape"]["solid_count"],
        "solid_count_equal": before["shape"]["solid_count"] == after["shape"]["solid_count"],
        "volume_before": volume_before,
        "volume_after": volume_after,
        "volume_rel_error": volume_rel_error,
        "bbox_max_abs_error": bbox_max_abs_error,
    }
