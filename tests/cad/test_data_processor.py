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


# ---------------------------------------------------------------------------
# Phase 4: geometry evidence brief handed to the Reflector
# ---------------------------------------------------------------------------
def test_evidence_brief_reports_geometry_failure(processor):
    sample = _sample()
    processor.answer_is_correct(BOX_WRONG, sample["target"])

    feedback = processor.build_environment_feedback(
        question=sample["question"],
        prediction=BOX_WRONG,
        target=sample["target"],
        is_correct=False,
    )
    brief = json.loads(feedback)

    assert brief["verdict"] == "incorrect"
    assert brief["execution"]["status"] == "success"
    assert brief["execution"]["failure_type"] == "dimension_mismatch"
    assert any(check["name"] == "volume" for check in brief["failed_checks"])
    assert "actual.volume" in brief["evidence_refs"]
    assert "verdict" in brief["evidence_refs"]
    assert brief["task_id"] == "cad-box-001"


def test_evidence_brief_uses_the_execution_cache(processor):
    sample = _sample()
    processor.answer_is_correct(BOX_OK, sample["target"])
    processor.build_environment_feedback(
        question="q", prediction=BOX_OK, target=sample["target"], is_correct=True
    )

    assert processor.stats()["executions"] == 1


def test_evidence_brief_without_execution_is_explicit(processor):
    sample = _sample()

    feedback = processor.build_environment_feedback(
        question="q", prediction=BOX_OK, target=sample["target"], is_correct=False
    )
    brief = json.loads(feedback)

    assert brief["verdict"] == "incorrect"
    assert "no CAD execution evidence" in brief["note"]
    assert brief["evidence_refs"] == ["verdict"]


def test_evidence_brief_reports_kernel_failure(processor):
    sample = _sample()
    failing = (
        'import cadquery as cq\n\n'
        'result = cq.Workplane("XY").box(10, 10, 10).edges("|Z").fillet(500)\n'
    )
    processor.answer_is_correct(failing, sample["target"])

    brief = json.loads(
        processor.build_environment_feedback(
            question="q", prediction=failing, target=sample["target"], is_correct=False
        )
    )

    assert brief["execution"]["failure_type"] == "kernel_operation_failed"
    assert brief["execution"]["exception_type"] == "StdFail_NotDone"
    assert "execution.exception_message" in brief["evidence_refs"]


def test_execution_grading_mode_ignores_geometry(cad_workdir):
    """Ablation A4: a program that runs counts as correct even if geometry is wrong."""
    from eval.cad.data_processor import DataProcessor

    sample = _sample()
    processor = DataProcessor(
        task_name="cad_test",
        run_root=str(cad_workdir / "runs_exec"),
        grading_mode="execution",
    )

    assert processor.answer_is_correct(BOX_WRONG, sample["target"]) is True
    # the geometry evidence is still produced, it just does not decide the verdict
    evidence = processor.evidence_for(BOX_WRONG, sample["target"])
    assert evidence["constraints"]["passed"] is False


def test_unknown_grading_mode_is_rejected(cad_workdir):
    from eval.cad.data_processor import DataProcessor

    with pytest.raises(ValueError):
        DataProcessor(task_name="x", run_root=str(cad_workdir), grading_mode="bogus")
