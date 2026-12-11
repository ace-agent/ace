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
