"""STEP export/import and round-trip tests."""

import cadquery as cq
import pytest

from cadkit.geometry_inspector import inspect_workplane
from cadkit.step_io import export_step, import_step, roundtrip_check


SHAPES = {
    "box": lambda: cq.Workplane("XY").box(60, 40, 10),
    "fillet": lambda: cq.Workplane("XY").box(60, 40, 10).edges("|Z").fillet(3),
    "hole": lambda: cq.Workplane("XY").box(60, 40, 10).faces(">Z").workplane().hole(6),
}


@pytest.mark.parametrize("name", sorted(SHAPES))
def test_step_roundtrip_preserves_geometry(name, cad_workdir):
    workplane = SHAPES[name]()
    path = cad_workdir / f"{name}.step"

    result = roundtrip_check(workplane, path)

    assert result["passed"] is True, result
    assert result["export"]["success"] is True
    assert result["export"]["size_bytes"] > 0
    assert result["differences"]["volume_rel_error"] < 1e-6
    assert result["differences"]["solid_count_equal"] is True
    assert result["differences"]["bbox_max_abs_error"] < 1e-6
    assert result["after"]["shape"]["is_valid"] is True


def test_export_creates_parent_directories(cad_workdir):
    path = cad_workdir / "nested" / "deeper" / "model.step"
    result = export_step(cq.Workplane("XY").box(10, 10, 10), path)

    assert result["success"] is True
    assert path.exists()


def test_export_reports_failure_instead_of_pretending_success(cad_workdir):
    # a regular file occupies the path that should become a directory
    blocker = cad_workdir / "blocker"
    blocker.write_text("not a directory", encoding="utf-8")
    target = blocker / "model.step"

    result = export_step(cq.Workplane("XY").box(10, 10, 10), target)

    assert result["success"] is False
    assert result["exists"] is False
    assert result["error"]


def test_import_step_missing_file(cad_workdir):
    with pytest.raises(FileNotFoundError):
        import_step(cad_workdir / "does_not_exist.step")


def test_import_step_empty_file(cad_workdir):
    empty = cad_workdir / "empty.step"
    empty.write_text("", encoding="utf-8")

    with pytest.raises(ValueError):
        import_step(empty)


def test_roundtrip_reports_failure_when_export_fails(cad_workdir):
    blocker = cad_workdir / "blocker"
    blocker.write_text("x", encoding="utf-8")

    result = roundtrip_check(cq.Workplane("XY").box(1, 1, 1), blocker / "m.step")

    assert result["passed"] is False
    assert result["error"]


def test_roundtrip_before_report_matches_direct_inspection(cad_workdir):
    workplane = SHAPES["hole"]()
    result = roundtrip_check(workplane, cad_workdir / "hole.step")

    direct = inspect_workplane(workplane)
    assert result["before"]["shape"]["volume"] == pytest.approx(
        direct["shape"]["volume"], rel=1e-12
    )
