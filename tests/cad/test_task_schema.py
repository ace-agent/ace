"""Task schema tests: validation, serialisation and the ACE sample mapping."""

import json

import pytest

from cadkit.task_schema import (
    CadTask,
    TaskValidationError,
    load_task,
    load_tasks,
    parse_target,
)


VALID = {
    "task_id": "box-001",
    "instruction": "Create a 60x40x10 mm rectangular block centred at the origin.",
    "units": "mm",
    "coordinate_system": {"origin": "part_centre", "z_axis": "up"},
    "constraints": {
        "expected_solid_count": 1,
        "bbox_size": {"x": 60.0, "y": 40.0, "z": 10.0},
        "volume": {"target": 24000.0},
    },
    "tolerances": {"length": 0.01, "volume_rel": 0.001},
    "output_format": "step",
    "metadata": {"difficulty": "easy", "license": "CC0"},
}


def test_valid_task_roundtrips():
    task = CadTask.from_dict(VALID)
    again = CadTask.from_dict(task.to_dict())

    assert again == task
    assert task.units == "mm"
    assert task.constraints["expected_solid_count"] == 1


def test_missing_required_field_is_rejected():
    raw = dict(VALID)
    del raw["instruction"]

    with pytest.raises(TaskValidationError) as excinfo:
        CadTask.from_dict(raw)
    assert "missing field" in str(excinfo.value)


def test_unknown_field_is_rejected():
    raw = dict(VALID)
    raw["constraint"] = {"typo": True}

    with pytest.raises(TaskValidationError) as excinfo:
        CadTask.from_dict(raw)
    assert "unknown field" in str(excinfo.value)


@pytest.mark.parametrize("bad_units", ["inch", "MM", "", None, 5])
def test_invalid_units_are_rejected(bad_units):
    raw = dict(VALID, units=bad_units)

    with pytest.raises(TaskValidationError):
        CadTask.from_dict(raw)


def test_invalid_output_format_is_rejected():
    with pytest.raises(TaskValidationError):
        CadTask.from_dict(dict(VALID, output_format="stl"))


def test_negative_tolerance_is_rejected():
    with pytest.raises(TaskValidationError) as excinfo:
        CadTask.from_dict(dict(VALID, tolerances={"length": -0.1}))
    assert "tolerance" in str(excinfo.value)


def test_non_numeric_tolerance_is_rejected():
    with pytest.raises(TaskValidationError):
        CadTask.from_dict(dict(VALID, tolerances={"length": "0.1"}))


def test_sample_contract_matches_ace_keys():
    sample = CadTask.from_dict(VALID).to_sample()

    assert set(sample) == {"context", "question", "target", "others"}
    for key in ("context", "question", "target"):
        assert isinstance(sample[key], str) and sample[key]

    # context must be machine-readable (it is what the Curator receives)
    context = json.loads(sample["context"])
    assert context["task_id"] == "box-001"
    assert context["constraints"]["expected_solid_count"] == 1


def test_sample_target_carries_grading_payload():
    task = CadTask.from_dict(VALID)
    payload = parse_target(task.to_sample()["target"])

    assert payload["task_id"] == "box-001"
    assert payload["units"] == "mm"
    assert payload["constraints"] == task.constraints
    assert payload["tolerances"] == task.tolerances


def test_sample_question_lists_constraints_and_units():
    question = CadTask.from_dict(VALID).to_sample()["question"]

    assert VALID["instruction"] in question
    assert "Units: mm" in question
    assert "expected_solid_count" in question
    assert "Output format: step" in question


def test_private_metadata_never_reaches_the_prompt():
    raw = dict(VALID, metadata={"difficulty": "easy", "_reference_faces": 6})
    sample = CadTask.from_dict(raw).to_sample()

    context = json.loads(sample["context"])
    assert "difficulty" in context["metadata"]
    assert "_reference_faces" not in context["metadata"]
    assert "reference_faces" not in sample["question"]
    # still available to tooling, just not to the model
    assert sample["others"]["private_metadata"]["_reference_faces"] == 6


def test_parse_target_is_tolerant_of_bad_input():
    assert parse_target("not json")["constraints"] == {}
    assert parse_target("")["task_id"] is None
    assert parse_target(json.dumps([1, 2]))["task_id"] is None


def test_load_task_from_file(cad_workdir):
    path = cad_workdir / "task.json"
    path.write_text(json.dumps(VALID), encoding="utf-8")

    task = load_task(path)
    assert task.task_id == "box-001"


def test_load_tasks_from_array_and_jsonl(cad_workdir):
    second = dict(VALID, task_id="box-002")

    array_path = cad_workdir / "tasks.json"
    array_path.write_text(json.dumps([VALID, second]), encoding="utf-8")
    assert [t.task_id for t in load_tasks(array_path)] == ["box-001", "box-002"]

    wrapped_path = cad_workdir / "wrapped.json"
    wrapped_path.write_text(json.dumps({"tasks": [VALID]}), encoding="utf-8")
    assert [t.task_id for t in load_tasks(wrapped_path)] == ["box-001"]

    jsonl_path = cad_workdir / "tasks.jsonl"
    jsonl_path.write_text(
        "\n".join(json.dumps(item) for item in (VALID, second)) + "\n", encoding="utf-8"
    )
    assert [t.task_id for t in load_tasks(jsonl_path)] == ["box-001", "box-002"]


def test_load_tasks_accepts_single_task_object(cad_workdir):
    path = cad_workdir / "one.json"
    path.write_text(json.dumps(VALID), encoding="utf-8")

    assert [task.task_id for task in load_tasks(path)] == ["box-001"]


def test_load_tasks_rejects_wrong_shape(cad_workdir):
    path = cad_workdir / "bad.json"
    path.write_text(json.dumps({"not_tasks": []}), encoding="utf-8")

    with pytest.raises(TaskValidationError):
        load_tasks(path)


def test_reference_model_is_optional_and_typed():
    task = CadTask.from_dict(VALID)
    assert task.reference_model is None

    with_ref = CadTask.from_dict(dict(VALID, reference_model="ref/box.step"))
    assert with_ref.reference_model == "ref/box.step"

    with pytest.raises(TaskValidationError):
        CadTask.from_dict(dict(VALID, reference_model=5))
