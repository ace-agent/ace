"""Reflection parsing, evidence validation and rendering (no LLM calls)."""

import json

import pytest

from eval.cad.reflection import (
    ALLOWED_SECTIONS,
    extract_brief,
    parse_reflection,
    render_reflection,
    validate_reflection,
)

BRIEF = {
    "task_id": "cad-seed-010",
    "execution": {"status": "kernel_operation_failed", "failure_type": "kernel_operation_failed",
                  "exception_type": "StdFail_NotDone", "exception_message": "BRep_API: command not done"},
    "evidence_refs": [
        "execution.status",
        "execution.failure_type",
        "execution.exception_type",
        "execution.exception_message",
        "actual.volume",
        "expected.volume",
        "topology.cylinders[0].radius",
        "verdict",
    ],
}


def _reflection(**overrides):
    payload = {
        "reasoning": "kernel rejected the cutter",
        "observations": [
            {"statement": "The kernel raised StdFail_NotDone", "evidence_ref": "execution.exception_type"}
        ],
        "hypotheses": [{"statement": "the fillet had no room", "confidence": 0.7}],
        "lessons": [
            {
                "statement": "keep cutter fillet radius below half the width",
                "applicability": {"operations": ["fillet"], "geometry": ["prismatic_body"], "preconditions": ["cutter_from_box"]},
                "evidence_refs": ["execution.exception_type"],
                "confidence": 0.6,
            }
        ],
        "recommended_delta": [
            {"section": "common_mistakes_to_avoid", "content": "check fillet radius against feature width"}
        ],
        "confidence": 0.65,
        "bullet_tags": [{"id": "err-00001", "tag": "helpful"}],
    }
    payload.update(overrides)
    return payload


# ---------------------------------------------------------------------------
# parsing
# ---------------------------------------------------------------------------
def test_parse_reflection_accepts_plain_json():
    assert parse_reflection(json.dumps(_reflection()))["reasoning"] == "kernel rejected the cutter"


def test_parse_reflection_accepts_fenced_and_prose_wrapped_json():
    fenced = "Here you go:\n```json\n" + json.dumps(_reflection()) + "\n```\nDone."
    assert parse_reflection(fenced) is not None

    prose = "Analysis: " + json.dumps(_reflection()) + " trailing words"
    assert parse_reflection(prose) is not None


def test_parse_reflection_returns_none_for_garbage():
    assert parse_reflection("no json here") is None
    assert parse_reflection("[1, 2, 3]") is None
    assert parse_reflection("") is None


def test_extract_brief_reads_json_feedback():
    feedback = json.dumps(BRIEF)
    assert extract_brief(feedback)["task_id"] == "cad-seed-010"


def test_extract_brief_returns_none_for_official_feedback():
    assert extract_brief("Predicted answer does not match ground truth") is None
    assert extract_brief(None) is None


# ---------------------------------------------------------------------------
# validation
# ---------------------------------------------------------------------------
def test_valid_reflection_is_kept_intact():
    validated = validate_reflection(_reflection(), BRIEF)

    assert validated["evidence_available"] is True
    assert len(validated["observations"]) == 1
    assert len(validated["lessons"]) == 1
    assert validated["refs_used"] == ["execution.exception_type"]
    assert validated["dropped"] == []
    assert validated["bullet_tags"] == [{"id": "err-00001", "tag": "helpful"}]


def test_observation_with_unknown_ref_is_dropped():
    reflection = _reflection(
        observations=[
            {"statement": "made up", "evidence_ref": "actual.secret"},
            {"statement": "volume was wrong", "evidence_ref": "actual.volume"},
        ]
    )
    validated = validate_reflection(reflection, BRIEF)

    assert [item["statement"] for item in validated["observations"]] == ["volume was wrong"]
    assert validated["dropped"][0]["kind"] == "observation"
    assert "actual.secret" in validated["dropped"][0]["reason"]


def test_observation_without_ref_is_dropped_when_evidence_exists():
    reflection = _reflection(observations=[{"statement": "no citation"}])
    validated = validate_reflection(reflection, BRIEF)

    assert validated["observations"] == []
    assert "unknown evidence_ref" in validated["dropped"][0]["reason"]


def test_lesson_without_applicability_is_dropped():
    reflection = _reflection(
        lessons=[{"statement": "x", "evidence_refs": ["actual.volume"]}]
    )
    validated = validate_reflection(reflection, BRIEF)

    assert validated["lessons"] == []
    assert "applicability" in validated["dropped"][0]["reason"]


def test_lesson_with_unknown_ref_is_dropped():
    reflection = _reflection(
        lessons=[
            {
                "statement": "x",
                "applicability": {"operations": ["fillet"]},
                "evidence_refs": ["actual.volume", "made.up"],
            }
        ]
    )
    validated = validate_reflection(reflection, BRIEF)

    assert validated["lessons"] == []
    assert "unknown evidence_refs" in validated["dropped"][0]["reason"]


def test_delta_section_must_exist():
    reflection = _reflection(
        recommended_delta=[
            {"section": "CAD_FEATURE_STRATEGIES", "content": "not yet a playbook section"},
            {"section": "common_mistakes_to_avoid", "content": "ok"},
        ]
    )
    validated = validate_reflection(reflection, BRIEF)

    assert [delta["section"] for delta in validated["recommended_delta"]] == [
        "common_mistakes_to_avoid"
    ]
    assert "unknown section" in validated["dropped"][0]["reason"]


def test_delta_items_are_truncated_to_two():
    reflection = _reflection(
        recommended_delta=[
            {"section": "others", "content": f"rule {index}"} for index in range(4)
        ]
    )
    validated = validate_reflection(reflection, BRIEF)

    assert len(validated["recommended_delta"]) == 2
    assert any("truncated" in item["reason"] for item in validated["dropped"])


def test_all_allowed_sections_are_accepted():
    for section in ALLOWED_SECTIONS:
        validated = validate_reflection(
            _reflection(recommended_delta=[{"section": section, "content": "x"}]), BRIEF
        )
        assert len(validated["recommended_delta"]) == 1, section


def test_invalid_bullet_tag_is_dropped():
    reflection = _reflection(
        bullet_tags=[{"id": "err-00001", "tag": "brilliant"}, {"id": "err-00002", "tag": "harmful"}]
    )
    validated = validate_reflection(reflection, BRIEF)

    assert validated["bullet_tags"] == [{"id": "err-00002", "tag": "harmful"}]


def test_confidence_is_clamped():
    validated = validate_reflection(_reflection(confidence=7.5), BRIEF)
    assert validated["confidence"] == 1.0

    validated = validate_reflection(_reflection(confidence="nonsense"), BRIEF)
    assert validated["confidence"] == 0.5


def test_without_evidence_uncited_observations_are_allowed():
    validated = validate_reflection(_reflection(), None)

    assert validated["evidence_available"] is False
    assert len(validated["observations"]) == 1


# ---------------------------------------------------------------------------
# rendering
# ---------------------------------------------------------------------------
def test_render_contains_accepted_items_and_drop_count():
    validated = validate_reflection(
        _reflection(observations=[{"statement": "made up", "evidence_ref": "actual.secret"},
                                  {"statement": "real", "evidence_ref": "actual.volume"}]),
        BRIEF,
    )
    rendered = render_reflection(validated)
    payload = json.loads(rendered)

    assert payload["verdict"] == "evidence_grounded"
    assert payload["evidence_available"] is True
    assert payload["dropped_items"] == 1
    assert [item["statement"] for item in payload["observations"]] == ["real"]
    assert "made up" not in rendered
    # refs cited by accepted observations *and* accepted lessons
    assert payload["evidence_refs_used"] == ["actual.volume", "execution.exception_type"]


def test_render_reflection_carries_bullet_tags():
    validated = validate_reflection(_reflection(), BRIEF)
    validated["bullet_tags"] = [{"id": "err-00001", "tag": "harmful"}]

    payload = json.loads(render_reflection(validated))
    assert payload["bullet_tags"] == [{"id": "err-00001", "tag": "harmful"}]


# ---------------------------------------------------------------------------
# CadReflector wrapper (LLM call monkeypatched, no network)
# ---------------------------------------------------------------------------
def _make_reflector():
    from eval.cad.reflection import CadReflector

    return CadReflector(None, "deepseek", "fake-model", 256)


def test_cad_reflector_validates_and_renders(monkeypatch):
    from ace.core import Reflector

    raw = json.dumps(
        _reflection(
            observations=[
                {"statement": "hallucinated", "evidence_ref": "actual.secret"},
                {"statement": "kernel rejected", "evidence_ref": "execution.exception_type"},
            ]
        )
    )
    tags = [{"id": "err-00001", "tag": "helpful"}]

    def fake_reflect(self, *args, **kwargs):
        assert json.loads(kwargs["environment_feedback"])["task_id"] == "cad-seed-010"
        return raw, tags, {"call_time": 0.1}

    monkeypatch.setattr(Reflector, "reflect", fake_reflect)
    reflector = _make_reflector()

    text, returned_tags, info = reflector.reflect(
        question="q",
        reasoning_trace="t",
        predicted_answer="p",
        ground_truth=None,
        environment_feedback=json.dumps(BRIEF),
        bullets_used="",
        call_id="train_e_1_s_1_round_0",
    )

    payload = json.loads(text)
    assert returned_tags == tags
    assert info == {"call_time": 0.1}
    assert payload["dropped_items"] == 1
    assert [item["statement"] for item in payload["observations"]] == ["kernel rejected"]
    assert payload["bullet_tags"] == tags

    validation = reflector.validation_for("train_e_1_s_1_round_0")
    assert validation is not None
    assert validation["dropped"][0]["reason"].startswith("unknown evidence_ref")
    assert reflector.reflection_stats() == {
        "reflections": 1,
        "dropped_items": 1,
        "lessons": 1,
        "observations": 1,
        "evidence_available": 1,
    }


def test_cad_reflector_fails_open_on_unparseable_response(monkeypatch):
    from ace.core import Reflector

    def fake_reflect(self, *args, **kwargs):
        return "not json at all", [], {}

    monkeypatch.setattr(Reflector, "reflect", fake_reflect)
    reflector = _make_reflector()

    text, tags, _ = reflector.reflect(
        question="q",
        reasoning_trace="t",
        predicted_answer="p",
        ground_truth=None,
        environment_feedback="Predicted answer does not match ground truth",
        bullets_used="",
        call_id="c1",
    )

    assert text == "not json at all"
    assert tags == []
    assert reflector.reflection_stats()["reflections"] == 0
