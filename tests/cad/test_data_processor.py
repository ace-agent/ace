"""DataProcessor tests: sample mapping, grading, caching and reporting.

These tests exercise the real executor (subprocess), because the whole point of
the adapter is that a boolean answer implies a CAD run.
"""

import json
from pathlib import Path

import pytest

from cadkit.task_schema import load_task
from eval.cad.data_processor import DataProcessor, load_data

REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = REPO_ROOT / "examples" / "cad"
SEED_TEST = REPO_ROOT / "eval" / "cad" / "data" / "cad_seed_test.jsonl"

BOX_TASK = EXAMPLES / "tasks" / "box_60x40x10.json"
BOX_OK = (EXAMPLES / "programs" / "box_plain.py").read_text(encoding="utf-8")
BOX_WRONG = 'import cadquery as cq\n\nresult = cq.Workplane("XY").box(20, 20, 20)\n'
BOX_BROKEN = "result = (\n"


@pytest.fixture()
def processor(cad_workdir):
    return DataProcessor(task_name="cad_test", run_root=str(cad_workdir / "runs"))


def _sample(task_path=BOX_TASK):
    task = load_task(task_path)
    return task.to_sample()


def test_process_task_data_matches_ace_contract(processor):
    raw = load_data(str(SEED_TEST))
    samples = processor.process_task_data(raw)

    assert len(samples) == len(raw)
    for sample in samples:
        assert set(sample) >= {"context", "question", "target", "others"}
        assert isinstance(sample["target"], str)
        json.loads(sample["target"])  # grading payload must be JSON
        json.loads(sample["context"])
        assert sample["others"]["task_id"]


def test_correct_program_is_graded_true(processor):
    sample = _sample()

    assert processor.answer_is_correct(BOX_OK, sample["target"]) is True
    stats = processor.stats()
    assert stats["executions"] == 1
    assert stats["graded_correct"] == 1
    assert stats["by_status"] == {"success": 1}


def test_geometry_mismatch_is_graded_false(processor):
    sample = _sample()

    assert processor.answer_is_correct(BOX_WRONG, sample["target"]) is False
    stats = processor.stats()
    assert stats["by_status"] == {"success": 1}
    assert stats["by_failure_type"] == {"dimension_mismatch": 1}


def test_broken_program_is_graded_false_without_raising(processor):
    sample = _sample()

    assert processor.answer_is_correct(BOX_BROKEN, sample["target"]) is False
    assert processor.stats()["by_status"] == {"syntax_error": 1}


def test_repeated_grading_uses_the_cache(processor):
    sample = _sample()

    first = processor.answer_is_correct(BOX_OK, sample["target"])
    second = processor.answer_is_correct(BOX_OK, sample["target"])

    assert first is second is True
    assert processor.stats()["executions"] == 1


def test_evaluate_accuracy_reuses_cache(processor):
    sample = _sample()
    predictions = [BOX_OK, BOX_WRONG, BOX_BROKEN]
    targets = [sample["target"]] * 3

    accuracy = processor.evaluate_accuracy(predictions, targets)

    assert accuracy == pytest.approx(1 / 3)
    assert processor.stats()["executions"] == 3


def test_evaluate_accuracy_rejects_length_mismatch(processor):
    with pytest.raises(ValueError):
        processor.evaluate_accuracy([BOX_OK], [])


def test_evidence_is_retrievable(processor):
    sample = _sample()
    processor.answer_is_correct(BOX_OK, sample["target"])

    evidence = processor.evidence_for(BOX_OK, sample["target"])

    assert evidence is not None
    assert evidence["report"]["shape"]["volume"] == pytest.approx(24000.0, abs=1e-3)
    assert evidence["report"]["task_id"] == "cad-box-001"
    assert Path(evidence["report_path"]).exists()
    assert Path(evidence["step_path"]).exists()


def test_summary_is_written(processor, cad_workdir):
    sample = _sample()
    processor.answer_is_correct(BOX_OK, sample["target"])
    processor.answer_is_correct(BOX_WRONG, sample["target"])

    path = processor.write_summary(cad_workdir / "summary.json")
    payload = json.loads(path.read_text(encoding="utf-8"))

    assert payload["stats"]["executions"] == 2
    assert payload["stats"]["graded_correct"] == 1
    assert len(payload["executions"]) == 2


def test_run_directories_are_grouped_by_task(processor, cad_workdir):
    sample = _sample()
    processor.answer_is_correct(BOX_OK, sample["target"])
    processor.answer_is_correct(BOX_WRONG, sample["target"])

    task_dirs = list((cad_workdir / "runs" / "cad-box-001").iterdir())
    assert len(task_dirs) == 2  # one per distinct program hash


def test_target_without_task_id_still_grades(processor):
    sample = _sample()
    payload = json.loads(sample["target"])
    payload.pop("task_id")

    # unknown task id must not crash grading; it is still measurable
    result = processor.answer_is_correct(BOX_OK, json.dumps(payload))
    assert result is True
