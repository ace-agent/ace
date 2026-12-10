"""Level 1-2 geometry/topology inspection tests.

Every expected number here is derived from the design (e.g. 60x40x10 box) and
compared with kernel output; the report itself is never hand-written.
"""

import json
import math

import cadquery as cq
import pytest

from cadkit.geometry_inspector import (
    inspect_shape,
    inspect_workplane,
    is_empty_workplane,
    kernels,
)


# ---------------------------------------------------------------------------
# basic prismatic body
# ---------------------------------------------------------------------------
def test_box_report_is_kernel_derived():
    report = inspect_workplane(cq.Workplane("XY").box(60, 40, 10))

    assert report["shape"]["is_null"] is False
    assert report["shape"]["is_valid"] is True
    assert report["shape"]["shape_type"] == "Solid"
    assert report["shape"]["solid_count"] == 1
    assert report["shape"]["shell_count"] == 1

    assert report["topology"]["faces"] == 6
    assert report["topology"]["edges"] == 12
    assert report["topology"]["vertices"] == 8
    assert report["topology"]["faces_by_surface_type"] == {"GeomAbs_Plane": 6}
    assert report["topology"]["edges_by_curve_type"] == {"GeomAbs_Line": 12}
    assert report["topology"]["cylinders"] == []

    assert report["shape"]["volume"] == pytest.approx(60 * 40 * 10, abs=1e-6)
    assert report["shape"]["area"] == pytest.approx(2 * (60 * 40 + 40 * 10 + 60 * 10), abs=1e-6)
    assert report["shape"]["bbox"] == {
        "x": [-30.0, 30.0],
        "y": [-20.0, 20.0],
        "z": [-5.0, 5.0],
    }
    assert report["shape"]["bbox_size"] == pytest.approx([60.0, 40.0, 10.0], abs=1e-9)
    assert report["shape"]["centroid"] == pytest.approx([0.0, 0.0, 0.0], abs=1e-9)
    assert report["kernel"] == kernels()


# ---------------------------------------------------------------------------
# fillet: Compound wrapper, material removed, topology expanded
# ---------------------------------------------------------------------------
def test_fillet_report_detects_compound_and_volume_change():
    report = inspect_workplane(cq.Workplane("XY").box(60, 40, 10).edges("|Z").fillet(3))

    assert report["shape"]["is_valid"] is True
    assert report["shape"]["shape_type"] == "Compound"
    assert report["shape"]["solid_count"] == 1

    assert report["topology"]["faces"] == 10
    assert report["topology"]["edges"] == 24
    assert report["topology"]["vertices"] == 16
    assert report["topology"]["faces_by_surface_type"] == {
        "GeomAbs_Plane": 6,
        "GeomAbs_Cylinder": 4,
    }

    # a fillet always removes material from the box
    assert report["shape"]["volume"] < 24000.0
    assert report["shape"]["volume"] > 23000.0


# ---------------------------------------------------------------------------
# hole: cylindrical face with kernel-reported radius
# ---------------------------------------------------------------------------
def test_hole_report_exposes_cylinder_radius():
    report = inspect_workplane(
        cq.Workplane("XY").box(60, 40, 10).faces(">Z").workplane().hole(6)
    )

    expected_volume = 60 * 40 * 10 - math.pi * 3.0 ** 2 * 10
    assert report["shape"]["volume"] == pytest.approx(expected_volume, rel=1e-9)
    assert report["shape"]["solid_count"] == 1
    assert report["topology"]["faces"] == 7
    assert report["topology"]["faces_by_surface_type"]["GeomAbs_Cylinder"] == 1

    cylinders = report["topology"]["cylinders"]
    assert len(cylinders) == 1
    assert cylinders[0]["radius"] == pytest.approx(3.0, abs=1e-9)
    assert abs(cylinders[0]["axis_direction"][2]) == pytest.approx(1.0, abs=1e-9)


# ---------------------------------------------------------------------------
# multiple solids
# ---------------------------------------------------------------------------
def test_two_solids_are_counted_and_reported():
    workplane = (
        cq.Workplane("XY")
        .box(10, 10, 10)
        .union(cq.Workplane("XY").center(30, 0).box(10, 10, 10))
    )
    report = inspect_workplane(workplane)

    assert report["shape"]["solid_count"] == 2
    assert report["shape"]["is_valid"] is True
    assert report["shape"]["bbox_size"] == pytest.approx([40.0, 10.0, 10.0], abs=1e-9)


# ---------------------------------------------------------------------------
# empty workplane: val() is a Vector, so this must not crash
# ---------------------------------------------------------------------------
def test_empty_workplane_is_null_without_crashing():
    workplane = cq.Workplane("XY")
    assert is_empty_workplane(workplane) is True

    report = inspect_workplane(workplane)
    assert report["shape"]["is_null"] is True
    assert report["shape"]["is_valid"] is False
    assert report["shape"]["shape_type"] is None
    assert report["shape"]["solid_count"] == 0
    assert report["shape"]["volume"] == 0.0
    assert report["shape"]["centroid"] is None
    assert report["shape"]["bbox"] is None
    assert report["topology"]["faces"] == 0


# ---------------------------------------------------------------------------
# kernel failure surfaces as an exception
# ---------------------------------------------------------------------------
def test_impossible_fillet_raises_kernel_exception():
    with pytest.raises(Exception) as excinfo:
        cq.Workplane("XY").box(10, 10, 10).edges("|Z").fillet(50)

    message = f"{type(excinfo.value).__name__}: {excinfo.value}"
    # Phase 2 executor will classify this as kernel_operation_failed.
    assert "NotDone" in message or "not done" in message.lower()


# ---------------------------------------------------------------------------
# determinism & input validation
# ---------------------------------------------------------------------------
def test_repeated_inspection_is_byte_identical():
    workplane = cq.Workplane("XY").box(60, 40, 10).edges("|Z").fillet(3)
    first = inspect_workplane(workplane)
    second = inspect_workplane(workplane)

    assert first == second
    assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)


def test_inspect_shape_reports_kernel_versions():
    report = inspect_workplane(cq.Workplane("XY").box(1, 2, 3))
    assert report["kernel"]["cadquery"]
    assert report["kernel"]["ocp"]


@pytest.mark.parametrize("bad_input", [None, 42, "box", cq.Vector(0, 0, 0)])
def test_inspect_shape_rejects_non_shapes(bad_input):
    with pytest.raises(TypeError):
        inspect_shape(bad_input)


def test_inspect_shape_rejects_empty_workplane():
    with pytest.raises(TypeError):
        inspect_shape(cq.Workplane("XY"))
