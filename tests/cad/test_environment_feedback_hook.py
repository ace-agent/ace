"""The environment_feedback hook: official wording must survive unchanged."""

import json

from utils import build_environment_feedback


class _PlainProcessor:
    """Mimics the official finance/mind2web processors (no CAD evidence)."""

    def answer_is_correct(self, predicted, ground_truth):
        return predicted == ground_truth


class _EvidenceProcessor:
    def build_environment_feedback(self, *, question, prediction, target, is_correct):
        return json.dumps({"verdict": "correct" if is_correct else "incorrect",
                           "evidence_refs": ["verdict"]})


class _BrokenProcessor:
    def build_environment_feedback(self, **kwargs):
        raise RuntimeError("boom")


class _EmptyProcessor:
    def build_environment_feedback(self, **kwargs):
        return "   "


def test_official_wording_is_byte_identical():
    processor = _PlainProcessor()

    assert (
        build_environment_feedback(processor, "q", "p", "t", is_correct=False)
        == "Predicted answer does not match ground truth"
    )
    assert (
        build_environment_feedback(processor, "q", "p", "t", is_correct=True)
        == "Predicted answer matches ground truth"
    )


def test_task_specific_feedback_is_used_when_available():
    feedback = build_environment_feedback(_EvidenceProcessor(), "q", "p", "t", is_correct=False)

    assert json.loads(feedback)["verdict"] == "incorrect"


def test_broken_builder_falls_back_instead_of_raising():
    feedback = build_environment_feedback(_BrokenProcessor(), "q", "p", "t", is_correct=True)

    assert feedback == "Predicted answer matches ground truth"


def test_blank_builder_output_falls_back():
    feedback = build_environment_feedback(_EmptyProcessor(), "q", "p", "t", is_correct=False)

    assert feedback == "Predicted answer does not match ground truth"
