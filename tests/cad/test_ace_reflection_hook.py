"""Integration test: ACE really passes the geometry brief to the Reflector.

Uses fake agents and a fake processor, so no API key and no CAD run are needed.
It exercises ``ACE._train_single_sample`` end to end (correct and incorrect
branches) to prove the Phase 4 hook is wired into the real code path.
"""

import json
from pathlib import Path

from ace.ace import ACE


class FakeGenerator:
    model = "fake-generator"

    def __init__(self):
        self.calls = 0

    def generate(self, **kwargs):
        self.calls += 1
        response = json.dumps(
            {
                "reasoning": "fake reasoning",
                "bullet_ids": [],
                "final_answer": "result = cq.Workplane('XY').box(1, 1, 1)",
            }
        )
        return response, [], {}


class FakeReflector:
    model = "fake-reflector"

    def __init__(self):
        self.feedbacks = []

    def reflect(self, **kwargs):
        self.feedbacks.append(kwargs["environment_feedback"])
        return json.dumps({"reasoning": "fake", "bullet_tags": []}), [], {}


class FakeProcessor:
    def __init__(self, correct: bool):
        self.correct = correct
        self.grading_calls = 0

    def answer_is_correct(self, predicted, ground_truth):
        self.grading_calls += 1
        return self.correct

    def build_environment_feedback(self, *, question, prediction, target, is_correct):
        return f"EVIDENCE:{'correct' if is_correct else 'incorrect'}:{prediction[:20]}"


def _make_ace(reflector):
    ace = object.__new__(ACE)  # skip __init__: no clients, no API key
    ace.generator = FakeGenerator()
    ace.reflector = reflector
    ace.curator = None
    ace.playbook = "## STRATEGIES & INSIGHTS\n"
    ace.next_global_id = 1
    ace.max_tokens = 256
    ace.temperature = 0.0
    ace.extra_body = None
    ace.use_bulletpoint_analyzer = False
    ace.bulletpoint_analyzer = None
    return ace


def _run_single(ace, processor, workdir):
    logs = workdir / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    usage = workdir / "usage.jsonl"

    return ace._train_single_sample(
        task_dict={"question": "make a 1 mm cube", "context": "cad", "target": "target-payload"},
        data_processor=processor,
        step_id="train_e_1_s_1",
        epoch=1,
        step=1,
        usage_log_path=str(usage),
        log_dir=str(logs),
        config_params={
            "max_num_rounds": 1,
            "curator_frequency": 999,  # skip curator
            "token_budget": 80000,
            "use_json_mode": False,
            "no_ground_truth": False,
        },
        total_samples=1,
    )


def test_incorrect_attempt_sends_evidence_brief(cad_workdir):
    ace = _make_ace(FakeReflector())
    processor = FakeProcessor(correct=False)

    _run_single(ace, processor, cad_workdir)

    assert processor.grading_calls >= 1
    assert ace.reflector.feedbacks, "reflector was never called"
    assert ace.reflector.feedbacks[0].startswith("EVIDENCE:incorrect:")


def test_correct_attempt_sends_evidence_brief(cad_workdir):
    ace = _make_ace(FakeReflector())
    processor = FakeProcessor(correct=True)

    _run_single(ace, processor, cad_workdir)

    assert ace.reflector.feedbacks[0].startswith("EVIDENCE:correct:")


def test_processor_without_builder_keeps_official_wording(cad_workdir):
    class PlainProcessor:
        def answer_is_correct(self, predicted, ground_truth):
            return False

    ace = _make_ace(FakeReflector())

    _run_single(ace, PlainProcessor(), cad_workdir)

    assert ace.reflector.feedbacks[0] == "Predicted answer does not match ground truth"
