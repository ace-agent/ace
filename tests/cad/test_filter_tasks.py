"""Task filter tests (pure functions, no API calls)."""

import importlib.util
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]


def _load_filter():
    spec = importlib.util.spec_from_file_location(
        "filter_tasks", REPO_ROOT / "scripts" / "filter_tasks.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


filters = _load_filter()


# ---------------------------------------------------------------------------
# number extraction
# ---------------------------------------------------------------------------
def test_spelled_numbers_parse_text2cad_style():
    assert filters.spelled_numbers("a length of approximately zero point one one four nine meters") == [
        pytest.approx(0.1149)
    ]
    assert filters.spelled_numbers("width of zero point zero seven one eight") == [
        pytest.approx(0.0718)
    ]


def test_spelled_numbers_ignore_plain_prose():
    assert filters.spelled_numbers("the first part is a rectangular prism") == []


def test_extract_numbers_combines_digits_and_words():
    values = filters.extract_numbers("a 60 x 40 x 10 mm plate with a 6 mm hole")

    assert values[:5] == [60.0, 40.0, 10.0, 6.0]
    # nothing invented beyond the digits present
    assert all(value > 0 for value in values)


# ---------------------------------------------------------------------------
# G2 consistency
# ---------------------------------------------------------------------------
CONSTRAINTS = {
    "bbox_size": {"x": 60.0, "y": 40.0, "z": 10.0},
    "holes": {"count": 1, "diameter": 6.0, "positions": [[0, 0]], "through": True},
}


def test_derived_values_include_bbox_and_hole_diameter():
    values = filters.derived_values(CONSTRAINTS)

    assert values == [60.0, 40.0, 10.0, 6.0]


def test_consistent_instruction_scores_full_coverage():
    result = filters.consistency_coverage(
        "Create a 60 x 40 x 10 mm block with a 6 mm through hole.", CONSTRAINTS
    )

    assert result["coverage"] == pytest.approx(1.0)
    assert result["matched"] == 4


def test_mismatched_instruction_scores_low():
    result = filters.consistency_coverage(
        "Create a small bracket with two ribs.", CONSTRAINTS
    )

    assert result["coverage"] == 0.0


def test_partial_consistency_is_measured():
    result = filters.consistency_coverage(
        "Create a 60 x 40 mm plate (thickness to be chosen).", CONSTRAINTS
    )

    assert 0.0 < result["coverage"] < 1.0


# ---------------------------------------------------------------------------
# G3 de-duplication
# ---------------------------------------------------------------------------
def _task(task_id, instruction, sha=None):
    metadata = {"reference_program_sha256": sha} if sha else {}
    return {"task_id": task_id, "instruction": instruction, "metadata": metadata}


def test_duplicate_program_is_dropped():
    tasks = [_task("a", "make a box", sha="deadbeef"), _task("b", "make a plate", sha="deadbeef")]

    kept, dropped = filters.deduplicate(tasks)

    assert [task["task_id"] for task in kept] == ["a"]
    assert dropped[0]["reason"] == "duplicate_program"


def test_near_duplicate_instruction_is_dropped():
    base = (
        "Create a rectangular block with a length of sixty millimetres a width of forty "
        "millimetres and a height of ten millimetres then drill a centred through hole of "
        "six millimetres diameter and fillet the four vertical edges"
    )
    tasks = [
        _task("a", base),
        _task("b", base + " in the middle"),
        _task("c", "Extrude a circular boss on the top face and fillet its edges"),
    ]

    kept, dropped = filters.deduplicate(tasks)

    assert [task["task_id"] for task in kept] == ["a", "c"]
    assert dropped[0]["reason"] == "duplicate_instruction"


def test_dedup_threshold_is_configurable():
    base = "Create a rectangular block sixty by forty by ten with a centered hole"
    tasks = [_task("a", base), _task("b", base + " in the middle")]

    kept, dropped = filters.deduplicate(tasks, threshold=0.7)

    assert [task["task_id"] for task in kept] == ["a"]
    assert dropped[0]["reason"] == "duplicate_instruction"


# ---------------------------------------------------------------------------
# G4 screening selection
# ---------------------------------------------------------------------------
def test_aggregate_screening_computes_pass_rate():
    attempts = [
        {"t1": {"passed": True, "status": "success"}, "t2": {"passed": False, "status": "success"}},
        {"t1": {"passed": True, "status": "success"}, "t2": {"passed": True, "status": "success"}},
    ]

    totals = filters.aggregate_screening(attempts)

    assert totals["t1"]["pass_rate"] == 1.0
    assert totals["t2"]["pass_rate"] == 0.5
    assert totals["t2"]["attempts"] == 2


def test_selection_keeps_only_unsolved_but_solvable_tasks():
    tasks = [_task("never", "x"), _task("half", "y"), _task("always", "z")]
    rates = {
        "never": {"attempts": 2, "passed": 0, "pass_rate": 0.0},
        "half": {"attempts": 2, "passed": 1, "pass_rate": 0.5},
        "always": {"attempts": 2, "passed": 2, "pass_rate": 1.0},
    }

    kept, dropped = filters.select_by_pass_rate(tasks, rates)

    assert [task["task_id"] for task in kept] == ["half"]
    assert kept[0]["metadata"]["b0_pass_rate"] == 0.5
    reasons = {entry["task_id"]: entry["reason"] for entry in dropped}
    assert reasons == {"never": "unsolvable", "always": "saturated"}


def test_thresholds_are_configurable():
    tasks = [_task("half", "y"), _task("always", "z")]
    rates = {
        "half": {"attempts": 2, "passed": 1, "pass_rate": 0.5},
        "always": {"attempts": 2, "passed": 2, "pass_rate": 1.0},
    }

    kept, _ = filters.select_by_pass_rate(tasks, rates, keep_max=1.01)

    assert {task["task_id"] for task in kept} == {"half", "always"}


def test_token_cap_hits_are_infeasible_not_unsolvable():
    """An empty response caused by the token cap is a budget artifact."""
    tasks = [_task("truncated", "x"), _task("genuine_fail", "y")]
    rates = {
        "truncated": {"attempts": 2, "passed": 0, "pass_rate": 0.0, "cap_hits": 2},
        "genuine_fail": {"attempts": 2, "passed": 0, "pass_rate": 0.0, "cap_hits": 0},
    }

    kept, dropped = filters.select_by_pass_rate(tasks, rates)

    assert kept == []
    reasons = {entry["task_id"]: entry["reason"] for entry in dropped}
    assert reasons["truncated"] == "infeasible_budget"
    assert reasons["genuine_fail"] == "unsolvable"


def test_cap_hit_tolerance_is_configurable():
    tasks = [_task("truncated", "x")]
    rates = {"truncated": {"attempts": 3, "passed": 1, "pass_rate": 1 / 3, "cap_hits": 1}}

    kept, _ = filters.select_by_pass_rate(tasks, rates, max_cap_hits=1)

    assert [task["task_id"] for task in kept] == ["truncated"]
