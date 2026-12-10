"""Constraint validation tests: report + spec -> check-level results."""

import cadquery as cq
import pytest

from cadkit.evidence import make_report, round_floats, to_json
from cadkit.geometry_inspector import inspect_shape, inspect_workplane
from cadkit.validator import validate


def _box_report(width=60.0, depth=40.0, height=10.0):
    return inspect_workplane(cq.Workplane("XY").box(width, depth, height))


def test_matching_spec_passes():
    report = _box_report()
    result = validate(
        report,
        {
            "expected_solid_count": 1,
            "bbox_size": {"x": 60.0, "y": 40.0, "z": 10.0, "tolerance": 1e-6},
            "volume": {"target": 24000.0, "rel_tolerance": 1e-9},
        },
    )

    assert result["passed"] is True
    assert result["failed_checks"] == []
    names = [check["name"] for check in result["checks"]]
    assert names == [
        "shape_not_null",
        "shape_valid",
        "expected_solid_count",
        "bbox_x",
        "bbox_y",
        "bbox_z",
        "volume",
    ]
    for check in result["checks"]:
        assert set(check) == {"name", "passed", "expected", "actual", "tolerance"}


def test_wrong_solid_count_fails():
    workplane = (
        cq.Workplane("XY")
        .box(10, 10, 10)
        .union(cq.Workplane("XY").center(30, 0).box(10, 10, 10))
    )
    report = inspect_workplane(workplane)

    result = validate(report, {"expected_solid_count": 1})

    assert result["passed"] is False
    assert "expected_solid_count" in result["failed_checks"]


def test_bbox_tolerance_boundary():
    report = _box_report()

    tight = validate(report, {"bbox_size": {"x": 60.5, "tolerance": 0.1}})
    loose = validate(report, {"bbox_size": {"x": 60.5, "tolerance": 0.6}})

    assert tight["passed"] is False
    assert loose["passed"] is True


def test_volume_relative_tolerance():
    report = _box_report()

    too_tight = validate(report, {"volume": {"target": 24000.0, "rel_tolerance": 1e-9}})
    # 24000 * 1.001 = 24024 -> relative error 1e-3
    shifted = validate(report, {"volume": {"target": 24024.0, "rel_tolerance": 1e-3}})
    too_far = validate(report, {"volume": {"target": 24024.0, "rel_tolerance": 1e-4}})

    assert too_tight["passed"] is True
    assert shifted["passed"] is True
    assert too_far["passed"] is False


def test_empty_shape_fails_non_null_and_validity_checks():
    report = inspect_workplane(cq.Workplane("XY"))

    result = validate(report, {"expected_solid_count": 1})

    assert result["passed"] is False
    assert set(result["failed_checks"]) == {
        "shape_not_null",
        "shape_valid",
        "expected_solid_count",
    }


def test_empty_spec_still_checks_shape_health():
    report = _box_report()
    assert validate(report, {})["passed"] is True

    empty = inspect_workplane(cq.Workplane("XY"))
    assert validate(empty, {})["passed"] is False


def test_non_solid_shape_is_reported():
    """A bare face is a valid shape but must not pass a solid-count check."""
    face = cq.Workplane("XY").box(10, 10, 10).faces(">Z").val()
    report = inspect_shape(face)

    assert report["shape"]["solid_count"] == 0
    assert report["shape"]["shape_type"] == "Face"
    assert validate(report, {"expected_solid_count": 1})["passed"] is False
    # the face itself is a valid B-Rep, so validity alone is not the failure
    assert validate(report, {"expected_solid_count": 0})["passed"] is True


def test_make_report_has_expected_top_level_fields():
    inspection = _box_report()
    constraints = validate(inspection, {"expected_solid_count": 1})

    report = make_report(
        task_id="unit-test",
        inspection=inspection,
        constraints=constraints,
        generated_at="2026-01-01T00:00:00+00:00",
    )

    assert report["schema_version"] == "0.1.0"
    assert report["task_id"] == "unit-test"
    assert report["units"] == "mm"
    assert report["execution"] == {"status": "not_run", "exception": None}
    assert report["kernel"] == inspection["kernel"]
    assert report["shape"] == inspection["shape"]
    assert report["topology"] == inspection["topology"]
    assert report["constraints"]["passed"] is True
    assert report["generated_at"] == "2026-01-01T00:00:00+00:00"


def test_round_floats_normalises_values_and_repr():
    rounded = round_floats({"a": 1.23456789, "b": [1.0, 2.0000004], "c": True, "d": 3})

    assert rounded == {"a": 1.234568, "b": [1.0, 2.0], "c": True, "d": 3}
    assert round_floats(-1e-9) == 0.0


def test_to_json_is_stable_for_identical_inputs():
    report = make_report(
        task_id="stable",
        inspection=_box_report(),
        generated_at="2026-01-01T00:00:00+00:00",
    )
    assert to_json(report) == to_json(report)
    assert "24000.0" in to_json(report)


def test_validate_does_not_mutate_inputs():
    report = _box_report()
    snapshot = to_json(report)
    validate(report, {"expected_solid_count": 1, "volume": {"target": 24000.0}})

    assert to_json(report) == snapshot
