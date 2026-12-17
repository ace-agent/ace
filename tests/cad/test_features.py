"""Feature derivation tests: hole vs fillet, through/blind, wall thickness.

These are the Level 3 building blocks: without them a hole placed at the wrong
position still graded PASS because only volume/bbox were checked.
"""

import cadquery as cq
import pytest

from cadkit.features import (
    classify_cylinders,
    derive_constraints_from_report,
    derive_hole_spec,
    derive_topology_spec,
    is_through,
    min_opposing_plane_distance,
)
from cadkit.geometry_inspector import inspect_workplane
from cadkit.validator import validate


def _rect_holes(positions, diameter=5):
    return (
        cq.Workplane("XY")
        .box(60, 40, 10)
        .faces(">Z")
        .workplane()
        .pushPoints(positions)
        .hole(diameter)
    )


def test_concave_and_convex_cylinders_are_separated():
    fillet = inspect_workplane(cq.Workplane("XY").box(60, 40, 10).edges("|Z").fillet(3))
    hole = inspect_workplane(cq.Workplane("XY").box(60, 40, 10).faces(">Z").workplane().hole(6))

    fillet_groups = classify_cylinders(fillet)
    hole_groups = classify_cylinders(hole)

    assert len(fillet_groups["convex"]) == 4
    assert fillet_groups["concave"] == []
    assert len(hole_groups["concave"]) == 1
    assert hole_groups["convex"] == []


def test_fillet_and_hole_together_are_classified_correctly():
    report = inspect_workplane(
        cq.Workplane("XY").box(60, 40, 10).edges("|Z").fillet(3).faces(">Z").workplane().hole(6)
    )
    groups = classify_cylinders(report)

    # 4 fillet surfaces + 1 hole wall, both with radius 3 - only convexity tells them apart
    assert len(groups["convex"]) == 4
    assert len(groups["concave"]) == 1
    spec = derive_hole_spec(report)
    assert spec["count"] == 1
    assert spec["diameter"] == pytest.approx(6.0, abs=1e-6)


def test_hole_positions_are_derived():
    report = inspect_workplane(_rect_holes([(-20, -12), (20, -12), (20, 12), (-20, 12)]))

    spec = derive_hole_spec(report)

    assert spec["count"] == 4
    assert spec["diameter"] == pytest.approx(5.0, abs=1e-6)
    assert spec["through"] is True
    assert sorted(spec["positions"]) == [
        [-20.0, -12.0],
        [-20.0, 12.0],
        [20.0, -12.0],
        [20.0, 12.0],
    ]


def test_through_and_blind_are_distinguished():
    through = inspect_workplane(_rect_holes([(0, 0)], diameter=6))
    blind = inspect_workplane(
        cq.Workplane("XY").box(60, 40, 10).faces(">Z").workplane().hole(6, 5)
    )

    assert derive_hole_spec(through)["through"] is True
    assert derive_hole_spec(blind)["through"] is False
    assert is_through(blind, classify_cylinders(blind)["concave"][0]) is False


def test_through_hole_in_a_stepped_body_is_still_through():
    """The naive bbox comparison fails here: the local thickness differs."""
    report = inspect_workplane(
        cq.Workplane("XY")
        .box(60, 40, 10)
        .faces(">Z")
        .workplane()
        .circle(10)
        .extrude(5)
        .faces(">Z")
        .workplane()
        .pushPoints([(-20, -12), (20, -12), (20, 12), (-20, 12)])
        .hole(3)
    )

    spec = derive_hole_spec(report)

    assert spec["count"] == 4
    assert spec["through"] is True


def test_counterbore_is_grouped_by_diameter():
    report = inspect_workplane(
        cq.Workplane("XY").box(60, 40, 10).faces(">Z").workplane().cboreHole(6, 12, 3)
    )

    spec = derive_hole_spec(report)

    assert "groups" in spec
    diameters = sorted(group["diameter"] for group in spec["groups"])
    assert diameters == pytest.approx([6.0, 12.0], abs=1e-6)
    assert all(group["through"] for group in spec["groups"])


def test_wall_thickness_of_a_shelled_box():
    report = inspect_workplane(cq.Workplane("XY").box(60, 40, 20).faces(">Z").shell(-2))

    assert min_opposing_plane_distance(report) == pytest.approx(2.0, abs=1e-6)
    constraints = derive_constraints_from_report(report, include_wall_thickness=True)
    assert constraints["wall_thickness"]["target"] == pytest.approx(2.0, abs=1e-6)


def test_moved_holes_now_fail_grading():
    """The regression this whole layer exists for."""
    reference = inspect_workplane(_rect_holes([(-20, -12), (20, -12), (20, 12), (-20, 12)]))
    constraints = derive_constraints_from_report(reference)

    moved = inspect_workplane(_rect_holes([(-10, -5), (10, -5), (10, 5), (-10, 5)]))
    result = validate(moved, constraints)

    assert result["passed"] is False
    assert "holes.positions" in result["failed_checks"]
    # volume and bbox are identical, so only the Level 3 check can catch this
    assert "volume" not in result["failed_checks"]


def test_wrong_diameter_fails_count_and_diameter():
    reference = inspect_workplane(_rect_holes([(0, 0)], diameter=6))
    constraints = derive_constraints_from_report(reference)

    wrong = inspect_workplane(_rect_holes([(0, 0)], diameter=8))
    result = validate(wrong, constraints)

    assert result["passed"] is False
    assert any(name.endswith("diameter") for name in result["failed_checks"])


def test_blind_hole_rendered_through_fails():
    reference = inspect_workplane(_rect_holes([(0, 0)], diameter=6))
    constraints = derive_constraints_from_report(reference)

    blind = inspect_workplane(
        cq.Workplane("XY").box(60, 40, 10).faces(">Z").workplane().hole(6, 9)
    )
    result = validate(blind, constraints)

    assert result["passed"] is False
    assert any("through" in name for name in result["failed_checks"])


def test_slot_end_caps_are_reported_as_cylindrical_holes():
    """Documented behaviour: a stadium slot contributes two concave cylinders."""
    report = inspect_workplane(
        cq.Workplane("XY").box(60, 40, 10).faces(">Z").workplane().slot2D(30, 8).cutThruAll()
    )

    spec = derive_hole_spec(report)

    assert spec["count"] == 2
    assert spec["diameter"] == pytest.approx(8.0, abs=1e-6)
    assert spec["through"] is True


# ---------------------------------------------------------------------------
# topology constraints
# ---------------------------------------------------------------------------
def test_topology_spec_counts_cylinder_axes_only():
    box = inspect_workplane(cq.Workplane("XY").box(60, 40, 10))
    holed = inspect_workplane(
        cq.Workplane("XY").box(60, 40, 10).faces(">Z").workplane().hole(6)
    )

    assert derive_topology_spec(box) == {"cylinders": 0}
    assert derive_topology_spec(holed) == {"cylinders": 1}
    # face/edge counts are not derived: the same solid may be split differently
    assert "faces" not in derive_topology_spec(box)
    assert "edges" not in derive_topology_spec(box)


def test_topology_and_area_are_included_in_derived_constraints():
    report = inspect_workplane(cq.Workplane("XY").box(60, 40, 10).faces(">Z").workplane().hole(6))
    constraints = derive_constraints_from_report(report)

    assert constraints["topology"] == {"cylinders": 1}
    assert constraints["area"]["target"] == pytest.approx(report["shape"]["area"], abs=1e-6)


def test_topology_can_be_disabled():
    report = inspect_workplane(cq.Workplane("XY").box(10, 10, 10))
    constraints = derive_constraints_from_report(report, include_topology=False)

    assert "topology" not in constraints


def test_equivalent_constructions_share_topology():
    """Alternative valid routes must not be penalised."""
    hole = inspect_workplane(
        cq.Workplane("XY").box(60, 40, 10).faces(">Z").workplane().hole(6)
    )
    cut = inspect_workplane(
        cq.Workplane("XY").box(60, 40, 10).faces(">Z").workplane().circle(3).cutThruAll()
    )
    constraints = derive_constraints_from_report(hole)

    assert derive_topology_spec(hole) == derive_topology_spec(cut)
    assert validate(cut, constraints)["passed"] is True


def test_area_catches_same_volume_different_shape():
    """A tiny chamfer keeps volume/bbox within tolerance but changes the surface area."""
    reference = inspect_workplane(cq.Workplane("XY").box(60, 40, 10))
    constraints = derive_constraints_from_report(reference)

    chamfered = inspect_workplane(
        cq.Workplane("XY").box(60, 40, 10).edges(">Z").chamfer(0.01)
    )
    result = validate(chamfered, constraints)

    assert result["passed"] is False
    assert "area" in result["failed_checks"]
    assert "volume" not in result["failed_checks"]
    assert "bbox_x" not in result["failed_checks"]


def test_area_tolerance_can_be_relaxed():
    reference = inspect_workplane(cq.Workplane("XY").box(60, 40, 10))
    chamfered = inspect_workplane(
        cq.Workplane("XY").box(60, 40, 10).edges(">Z").chamfer(0.01)
    )
    spec = derive_constraints_from_report(reference)
    spec["area"]["rel_tolerance"] = 1e-2  # allow the small chamfer

    result = validate(chamfered, spec)

    assert result["passed"] is True, result["failed_checks"]


def test_split_hole_faces_are_one_hole():
    """OCCT may split one hole into two half-cylinders; it is still one hole."""
    reference = (
        cq.Workplane("XY").box(70, 75, 10)
        .faces(">Z").workplane().slot2D(36, 6).cutThruAll()
        .faces(">Z").workplane().pushPoints([(-17, 21), (17, -21)]).hole(5)
    )
    alternative = (
        cq.Workplane("XY").box(70, 75, 10)
        .cut(cq.Workplane("XY").slot2D(36, 6).pushPoints([(-17, 21), (17, -21)])
             .circle(2.5).extrude(20, both=True))
    )
    report_ref = inspect_workplane(reference)
    report_alt = inspect_workplane(alternative)

    # the alternative really does have more faces / cylindrical faces
    assert len(report_alt["topology"]["cylinders"]) > len(report_ref["topology"]["cylinders"])
    # but the part is the same, so grading must accept it
    result = validate(report_alt, derive_constraints_from_report(report_ref))
    assert result["passed"] is True, result["failed_checks"]


def test_near_equal_diameter_holes_are_merged_for_grading():
    """FutureCAD has holes differing by <0.05 mm; their groups must not overlap."""
    report = inspect_workplane(
        cq.Workplane("XY").box(60, 40, 10).faces(">Z").workplane()
        .pushPoints([(-15, 0)]).hole(3.0)
        .pushPoints([(15, 0)]).hole(3.02)
    )
    spec = derive_hole_spec(report)
    assert "groups" not in spec
    assert spec["count"] == 2
    assert spec["diameter"] == pytest.approx(3.01, abs=1e-6)
    assert validate(report, {"holes": spec})["passed"] is True
