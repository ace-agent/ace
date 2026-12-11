"""CadCurator wrapper: official curation output + CAD sidecar post-processing."""

import json

import pytest

from ace.core import Curator
from eval.cad.curator import CadCurator, make_store
from eval.cad.playbook import PlaybookStore, initial_playbook_text
from eval.cad.prompts.cad_curator import (
    CAD_CURATOR_PROMPT,
    CAD_CURATOR_PROMPT_NO_GT,
    _CAD_CURATOR_COMMON,
)

PLAYBOOK_AFTER = initial_playbook_text().replace(
    "## CAD_FEATURE_STRATEGIES\n",
    "## CAD_FEATURE_STRATEGIES\n\n"
    "[cfs-00001] helpful=0 harmful=0 :: Extrude cutters symmetrically for through cuts\n",
)

OPERATIONS = [
    {
        "type": "ADD",
        "section": "CAD_FEATURE_STRATEGIES",
        "content": "Extrude cutters symmetrically for through cuts",
        "meta": {
            "type": "feature_strategy",
            "applicability": {"operations": ["cut"]},
            "evidence_refs": ["actual.faces"],
            "confidence": 0.55,
        },
    }
]


def _make_curator(store=None):
    return CadCurator(None, "deepseek", "fake", 256, store=store)


def test_prompt_lists_all_cad_sections_and_formats():
    kwargs = dict(
        token_budget=80000,
        current_step=1,
        total_samples=2,
        playbook_stats="{}",
        recent_reflection="{}",
        current_playbook="## X",
        question_context="{}",
    )
    rendered = CAD_CURATOR_PROMPT.format(**kwargs)
    for section in (
        "CAD_DESIGN_RULES",
        "CAD_MODELING_RECIPES",
        "CAD_FEATURE_STRATEGIES",
        "CAD_SELECTION_STRATEGIES",
        "CAD_FAILURE_PATTERNS",
        "CAD_RECOVERY_STRATEGIES",
        "CAD_KERNEL_KNOWLEDGE",
        "CAD_VALIDATION_RULES",
        "CAD_CASE_MEMORY",
    ):
        assert section in rendered

    # the no-GT variant takes the same keyword fields and produces valid text
    rendered_no_gt = CAD_CURATOR_PROMPT_NO_GT.format(**kwargs)
    assert "CAD_FEATURE_STRATEGIES" in rendered_no_gt
    assert "meta" in rendered_no_gt
    assert "{current_playbook}" not in rendered_no_gt


def test_curator_applies_sidecar_metadata(cad_workdir, monkeypatch):
    def fake_curate(self, **kwargs):
        return PLAYBOOK_AFTER, 2, OPERATIONS, {"call_time": 0.1}

    monkeypatch.setattr(Curator, "curate", fake_curate)
    store = PlaybookStore(cad_workdir / "meta.jsonl", cad_workdir / "audit.jsonl")
    curator = _make_curator(store=store)

    text, next_id, operations, call_info = curator.curate(
        current_playbook=initial_playbook_text(),
        recent_reflection='{"lessons": []}',
        question_context=json.dumps({"task_id": "cad-seed-010"}),
        current_step=1,
        total_samples=2,
        token_budget=80000,
        playbook_stats={"total_bullets": 0},
        call_id="train_e_1_s_1",
    )

    assert next_id == 2
    assert call_info == {"call_time": 0.1}
    assert operations == OPERATIONS
    assert "cfs-00001" in text

    meta = store.load_meta()
    assert meta["cfs-00001"]["evidence"]["task_ids"] == ["cad-seed-010"]
    assert curator.summary_for("train_e_1_s_1")["added"] == ["cfs-00001"]
    assert curator.curation_stats()["added"] == 1


def test_curator_without_store_returns_official_output(monkeypatch):
    def fake_curate(self, **kwargs):
        return PLAYBOOK_AFTER, 2, OPERATIONS, {}

    monkeypatch.setattr(Curator, "curate", fake_curate)
    curator = _make_curator(store=None)

    text, next_id, operations, _ = curator.curate(
        current_playbook=initial_playbook_text(),
        recent_reflection="{}",
        question_context="{}",
        current_step=1,
        total_samples=1,
        token_budget=1000,
        playbook_stats={},
    )

    assert text == PLAYBOOK_AFTER
    assert curator.quality_report(text) == {}


def test_store_failure_falls_back_to_official_output(cad_workdir, monkeypatch):
    def fake_curate(self, **kwargs):
        return PLAYBOOK_AFTER, 2, OPERATIONS, {}

    class BoomStore:
        meta_path = cad_workdir / "meta.jsonl"
        audit_path = None

        def apply_curator_output(self, **kwargs):
            raise RuntimeError("boom")

    monkeypatch.setattr(Curator, "curate", fake_curate)
    curator = _make_curator(store=BoomStore())

    text, _, _, _ = curator.curate(
        current_playbook=initial_playbook_text(),
        recent_reflection="{}",
        question_context="{}",
        current_step=1,
        total_samples=1,
        token_budget=1000,
        playbook_stats={},
    )

    assert text == PLAYBOOK_AFTER
    assert curator.summary_for("curate") is None


def test_make_store_paths(cad_workdir):
    store = make_store(cad_workdir)

    assert store.meta_path == cad_workdir / "playbook_meta.jsonl"
    assert store.audit_path == cad_workdir / "playbook_audit.jsonl"


def test_quality_report_includes_curation_stats(cad_workdir, monkeypatch):
    def fake_curate(self, **kwargs):
        return PLAYBOOK_AFTER, 2, OPERATIONS, {}

    monkeypatch.setattr(Curator, "curate", fake_curate)
    store = PlaybookStore(cad_workdir / "meta.jsonl")
    curator = _make_curator(store=store)

    curator.curate(
        current_playbook=initial_playbook_text(),
        recent_reflection="{}",
        question_context=json.dumps({"task_id": "t1"}),
        current_step=1,
        total_samples=1,
        token_budget=1000,
        playbook_stats={},
        call_id="call-1",
    )
    report = curator.quality_report(PLAYBOOK_AFTER)

    assert report["curation_calls"] == 1
    assert report["added"] == 1
    assert report["meta_path"].endswith("meta.jsonl")
