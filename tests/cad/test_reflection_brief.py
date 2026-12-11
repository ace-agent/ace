"""Reflection brief tests: faithful, citable, bounded, deterministic."""

import json

import tiktoken

from cadkit.evidence import build_reflection_brief, make_report


def _report(cylinders=1, failed=None, exception=None, status="success"):
    shape = {
        "is_null": False,
        "is_valid": True,
        "shape_type": "Compound",
        "solid_count": 1,
        "shell_count": 1,
        "volume": 23640.000001,
        "area": 6993.9,
        "centroid": [0.0, 0.0, 0.0],
        "bbox": {"x": [-30.0, 30.0], "y": [-20.0, 20.0], "z": [-5.0, 5.0]},
        "bbox_size": [60.0, 40.0, 10.0],
    }
    topology = {
        "faces": 11,
        "edges": 28,
        "vertices": 20,
        "faces_by_surface_type": {"GeomAbs_Plane": 6, "GeomAbs_Cylinder": cylinders},
        "edges_by_curve_type": {"GeomAbs_Line": 24, "GeomAbs_Circle": 8},
        "cylinders": [
            {
                "radius": 3.0,
                "axis_direction": [0.0, 0.0, 1.0],
                "axis_location": [-27.0 + index, -17.0, -5.0],
            }
            for index in range(cylinders)
        ],
    }
    checks = [
        {"name": "shape_not_null", "passed": True, "expected": "not_null", "actual": "not_null", "tolerance": 0},
        {"name": "shape_valid", "passed": True, "expected": True, "actual": True, "tolerance": 0},
        {"name": "expected_solid_count", "passed": True, "expected": 1, "actual": 1, "tolerance": 0},
        {"name": "bbox_x", "passed": True, "expected": 60.0, "actual": 60.0, "tolerance": 0.01},
        {"name": "bbox_y", "passed": True, "expected": 40.0, "actual": 40.0, "tolerance": 0.01},
        {"name": "bbox_z", "passed": True, "expected": 10.0, "actual": 10.0, "tolerance": 0.01},
        {"name": "volume", "passed": True, "expected": 23640.0, "actual": 23640.0, "tolerance": 0.001},
    ]
    checks.extend(failed or [])
    return make_report(
        task_id="cad-seed-011",
        inspection={"units": "mm", "kernel": {"cadquery": "2.8.0", "ocp": "7.9.3.1"}, "shape": shape, "topology": topology},
        execution={
            "status": status,
            "failure_type": None if status == "success" else status,
            "exception": exception,
            "roundtrip": {"passed": True},
        },
        constraints={"passed": not failed, "checks": checks, "failed_checks": []},
    )


def test_brief_copies_values_from_the_report():
    brief = build_reflection_brief(_report())

    assert brief["task_id"] == "cad-seed-011"
    assert brief["units"] == "mm"
    assert brief["actual"]["volume"] == 23640.000001
    assert brief["actual"]["solid_count"] == 1
    assert brief["actual"]["bbox_size"] == [60.0, 40.0, 10.0]
    assert brief["actual"]["faces"] == 11
    assert brief["expected"]["solid_count"] == 1
    assert brief["expected"]["volume"] == 23640.0
    assert brief["execution"]["status"] == "success"
    assert brief["execution"]["roundtrip_passed"] is True


def test_brief_contains_only_citable_refs():
    brief = build_reflection_brief(_report())
    refs = brief["evidence_refs"]

    assert len(refs) == len(set(refs)), "refs must be unique"
    assert "execution.status" in refs
    assert "actual.volume" in refs
    assert "expected.volume" in refs
    # every ref must be resolvable through the documented naming scheme
    assert all(ref.split(".")[0] in {"execution", "expected", "actual", "topology", "failed_checks", "verdict"} for ref in refs)


def test_failed_checks_are_listed_with_refs():
    failed = [
        {"name": "volume", "passed": False, "expected": 23640.0, "actual": 24000.0, "tolerance": 0.001},
        {"name": "bbox_x", "passed": False, "expected": 60.0, "actual": 20.0, "tolerance": 0.01},
    ]
    brief = build_reflection_brief(_report(failed=failed))

    names = [check["name"] for check in brief["failed_checks"]]
    assert names == ["volume", "bbox_x"]
    assert "failed_checks.volume" in brief["evidence_refs"]
    assert "failed_checks.bbox_x" in brief["evidence_refs"]


def test_exception_is_truncated_and_reflected():
    exception = {"type": "StdFail_NotDone", "message": "BRep_API: command not done" * 50}
    brief = build_reflection_brief(_report(status="kernel_operation_failed", exception=exception))

    assert brief["execution"]["failure_type"] == "kernel_operation_failed"
    assert brief["execution"]["exception_type"] == "StdFail_NotDone"
    assert len(brief["execution"]["exception_message"]) <= 300
    assert "execution.exception_message" in brief["evidence_refs"]


def test_policy_violations_become_the_exception_message():
    exception = {"type": "ProgramPolicy", "violations": ["line 1: import of 'os' is not allowed"]}
    brief = build_reflection_brief(_report(status="forbidden_api", exception=exception))

    assert "os" in brief["execution"]["exception_message"]


def test_cylinders_are_truncated():
    brief = build_reflection_brief(_report(cylinders=9), max_cylinders=3)

    assert brief["topology"]["cylinder_count"] == 9
    assert len(brief["topology"]["cylinders"]) == 3
    assert "topology.cylinders[2].radius" in brief["evidence_refs"]
    assert "topology.cylinders[3].radius" not in brief["evidence_refs"]


def test_brief_is_deterministic():
    report = _report(cylinders=2, failed=[{"name": "volume", "passed": False, "expected": 1.0, "actual": 2.0, "tolerance": 0.0}])
    first = json.dumps(build_reflection_brief(report), sort_keys=True)
    second = json.dumps(build_reflection_brief(report), sort_keys=True)

    assert first == second


def test_brief_stays_within_token_budget():
    """The brief is the Reflector's only geometry input; keep it small."""
    encoding = tiktoken.get_encoding("cl100k_base")
    brief = build_reflection_brief(_report(cylinders=40), max_cylinders=5)

    text = json.dumps(brief, ensure_ascii=False, indent=2)
    assert len(encoding.encode(text)) < 1200


def test_empty_report_produces_a_usable_brief():
    brief = build_reflection_brief({})

    assert brief["task_id"] is None
    assert brief["actual"]["volume"] is None
    assert brief["execution"]["status"] is None
    assert "actual.volume" in brief["evidence_refs"]


def test_expected_falls_back_to_task_constraints():
    class Task:
        constraints = {"expected_solid_count": 2, "bbox_size": {"x": 1.0, "y": 2.0, "z": 3.0}}

    report = _report()
    report["constraints"] = {"passed": None, "checks": [], "failed_checks": []}
    brief = build_reflection_brief(report, task=Task())

    assert brief["expected"]["solid_count"] == 2
    assert brief["expected"]["bbox_size"] == [1.0, 2.0, 3.0]
