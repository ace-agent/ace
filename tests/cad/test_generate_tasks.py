"""Programmatic task generator tests."""

import importlib.util
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]


def _load_generator():
    spec = importlib.util.spec_from_file_location(
        "generate_tasks", REPO_ROOT / "scripts" / "generate_tasks.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


generator = _load_generator()


def test_families_are_registered_with_four_components():
    for name, family in generator.FAMILIES.items():
        assert len(family) == 4, name  # params, program, instruction, coordinate system


def test_build_task_derives_constraints_and_keeps_text_consistent():
    params = {"L": 60, "W": 40, "H": 10}
    task = generator.build_task(
        family="box", params=params, style="standard", task_id="t-box", split="train", seed=1
    )

    assert task["constraints"]["bbox_size"] == {"x": 60.0, "y": 40.0, "z": 10.0}
    assert task["constraints"]["volume"]["target"] == pytest.approx(24000.0)
    assert task["constraints"]["topology"]["cylinders"] == 0
    assert task["constraints"]["area"]["target"] > 0
    assert "60" in task["instruction"] and "40" in task["instruction"]

    from scripts.filter_tasks import consistency_coverage

    coverage = consistency_coverage(task["instruction"], task["constraints"])
    assert coverage["coverage"] == pytest.approx(1.0)


def test_hole_family_instruction_mentions_positions_and_diameter():
    params = {
        "L": 60, "W": 40, "T": 10, "d": 6, "count": 2,
        "positions": [(-20.0, 0.0), (20.0, 0.0)],
    }
    task = generator.build_task(
        family="holes", params=params, style="verbose", task_id="t-holes", split="val", seed=2
    )

    assert task["constraints"]["holes"]["count"] == 2
    assert task["constraints"]["holes"]["diameter"] == pytest.approx(6.0)
    assert "6" in task["instruction"]
    assert task["metadata"]["instruction_style"] == "verbose"


def test_fillet_radius_never_exceeds_the_geometry():
    rng = generator.random.Random(11)

    for _ in range(20):
        params = generator.sample_parameters("fillet", rng)
        assert params["r"] < min(params["L"], params["W"]) / 2
        task = generator.build_task(
            family="fillet", params=params, style="terse",
            task_id=f"t-{params['r']}", split="train", seed=11,
        )
        assert task["constraints"]["topology"]["cylinders"] == 4


def test_generate_produces_balanced_unique_tasks():
    tasks = generator.generate(count=12, seed=5, styles=["standard", "terse"])

    assert len(tasks) == 12
    assert len({task["task_id"] for task in tasks}) == 12
    families = {task["metadata"]["family"] for task in tasks}
    assert len(families) >= 6
    splits = {task["metadata"]["split"] for task in tasks}
    assert splits <= {"train", "val", "test"}


def test_every_task_has_derived_level3_constraints():
    tasks = generator.generate(count=9, seed=3, styles=["standard"])

    for task in tasks:
        assert task["constraints"]["area"]["target"] > 0
        assert task["constraints"]["expected_solid_count"] == 1
        assert task["constraints"]["volume"]["target"] > 0


def test_medium_families_build_and_cover_the_instruction():
    from scripts.filter_tasks import consistency_coverage

    medium = ["med_holes_pocket", "med_fillet_holes", "med_boss_holes", "med_slot_holes"]
    tasks = generator.generate(count=8, seed=99, styles=["standard"], families=medium)

    assert len(tasks) == 8
    families = {task["metadata"]["family"] for task in tasks}
    assert families <= set(medium)

    for task in tasks:
        constraints = task["constraints"]
        holes = constraints["holes"]
        if "groups" in holes:  # slot end caps and holes have different diameters
            assert sum(group["count"] for group in holes["groups"]) >= 2
        else:
            assert holes["count"] >= 2
        coverage = consistency_coverage(task["instruction"], constraints)
        assert coverage["coverage"] >= 0.5


def test_unknown_family_is_rejected():
    with pytest.raises(KeyError):
        generator.generate(count=2, seed=1, styles=["standard"], families=["does_not_exist"])
