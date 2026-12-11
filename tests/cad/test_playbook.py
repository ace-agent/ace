"""CAD playbook layer: sections, parameterisation, sidecar, dedup/promote/prune."""

import json
import re

import pytest

from eval.cad.playbook import (
    CAD_SECTIONS,
    PlaybookStore,
    detect_task_specific_numbers,
    has_parameter_word,
    initial_playbook_text,
    is_parametric,
    jaccard,
    normalize_tokens,
    numbers_in,
    parse_entries,
    remove_entries,
    section_slug,
)


def _bullet(bullet_id, content, helpful=0, harmful=0):
    return f"[{bullet_id}] helpful={helpful} harmful={harmful} :: {content}"


def _playbook(*entries, sections=("CAD_FEATURE_STRATEGIES", "CAD_FAILURE_PATTERNS")):
    text = initial_playbook_text(sections)
    for entry in entries:
        section, line = entry
        text = text.replace(f"## {section}", f"## {section}\n\n{line}")
    return text


# ---------------------------------------------------------------------------
# sections & template
# ---------------------------------------------------------------------------
def test_every_cad_slug_is_min_three_letters_and_regex_visible():
    pattern = re.compile(r"\[([a-z]{3,}-\d{5})\]")
    for name, expected in CAD_SECTIONS.items():
        slug = section_slug(name)
        assert slug == expected, name
        assert len(slug) >= 3
        assert pattern.match(f"[{slug}-00001]"), name


def test_initial_playbook_contains_all_sections():
    text = initial_playbook_text()
    for name in CAD_SECTIONS:
        assert f"## {name}" in text


def test_shipped_template_matches_the_code():
    from pathlib import Path

    template = (
        Path(__file__).resolve().parents[2] / "configs" / "playbooks" / "cad_seed_initial.txt"
    ).read_text(encoding="utf-8-sig")

    for name in CAD_SECTIONS:
        assert f"## {name}" in template


# ---------------------------------------------------------------------------
# parsing
# ---------------------------------------------------------------------------
def test_parse_entries_tracks_sections():
    text = _playbook(
        ("CAD_FEATURE_STRATEGIES", _bullet("cfs-00001", "slot rule")),
        ("CAD_FAILURE_PATTERNS", _bullet("cfp-00002", "fillet too big", helpful=1)),
    )
    entries = parse_entries(text)

    assert [entry["id"] for entry in entries] == ["cfs-00001", "cfp-00002"]
    assert entries[0]["section"] == "CAD_FEATURE_STRATEGIES"
    assert entries[1]["section"] == "CAD_FAILURE_PATTERNS"
    assert entries[1]["helpful"] == 1
    assert entries[0]["content"] == "slot rule"


def test_remove_entries_keeps_headers():
    text = _playbook(
        ("CAD_FEATURE_STRATEGIES", _bullet("cfs-00001", "keep")),
        ("CAD_FEATURE_STRATEGIES", _bullet("cfs-00002", "drop")),
    )
    new_text, removed = remove_entries(text, ["cfs-00002"])

    assert removed == ["cfs-00002"]
    assert "cfs-00001" in new_text
    assert "cfs-00002" not in new_text
    assert "## CAD_FEATURE_STRATEGIES" in new_text


# ---------------------------------------------------------------------------
# parameterisation
# ---------------------------------------------------------------------------
def test_numbers_in_extracts_signed_decimals():
    assert numbers_in("60x40x10 plate, volume 23640.0 and -0.01 tolerance") == [
        60.0,
        40.0,
        10.0,
        23640.0,
        -0.01,
    ]


def test_task_specific_numbers_are_detected():
    task_numbers = numbers_in('{"task_id": "x", "bbox_size": {"x": 60.0, "y": 40.0}, "volume": 23640.0}')
    content = "For a 60x40 plate the expected volume is 23640.0 mm^3"

    specific = detect_task_specific_numbers(content, task_numbers)

    assert 60.0 in specific and 40.0 in specific and 23640.0 in specific


def test_generic_small_counts_are_ignored():
    content = "The four vertical edges need a fillet; check the 2 walls"

    assert detect_task_specific_numbers(content, [4.0, 2.0]) == []


def test_parameterised_rule_is_parametric():
    content = "volume = X*Y*Z; compare with the expected volume before checking dimensions"

    assert is_parametric(content, [60.0, 40.0, 10.0, 24000.0]) is True
    assert has_parameter_word(content) is True


def test_memorised_rule_is_not_parametric():
    content = "For a 60x40x10 box the volume is 24000.0"

    assert is_parametric(content, [60.0, 40.0, 10.0, 24000.0]) is False


def test_token_similarity():
    left = normalize_tokens("Use extrude(both=True) for through cuts")
    right = normalize_tokens("use extrude both true for through cuts")

    assert jaccard(left, right) > 0.8
    assert jaccard(left, normalize_tokens("fillet radius must be below half width")) < 0.2


# ---------------------------------------------------------------------------
# store
# ---------------------------------------------------------------------------
@pytest.fixture()
def store(cad_workdir):
    return PlaybookStore(
        meta_path=cad_workdir / "playbook_meta.jsonl",
        audit_path=cad_workdir / "playbook_audit.jsonl",
    )


def _add_operation(content, section="CAD_FEATURE_STRATEGIES", refs=None, confidence=0.6):
    return {
        "type": "ADD",
        "section": section,
        "content": content,
        "meta": {
            "type": "feature_strategy",
            "applicability": {"operations": ["cut"], "geometry": ["prismatic_body"]},
            "evidence_refs": refs or ["failed_checks.volume"],
            "confidence": confidence,
        },
    }


def test_new_bullet_gets_sidecar_metadata(store):
    before = initial_playbook_text()
    after = _playbook(
        ("CAD_FEATURE_STRATEGIES", _bullet("cfs-00001", "Extrude cutters symmetrically for through cuts")),
        sections=tuple(CAD_SECTIONS),
    )
    text, summary = store.apply_curator_output(
        playbook_before=before,
        playbook_after=after,
        operations=[_add_operation("Extrude cutters symmetrically for through cuts")],
        task_context=json.dumps({"task_id": "cad-seed-010"}),
        step=1,
    )

    assert summary["added"] == ["cfs-00001"]
    meta = store.load_meta()
    record = meta["cfs-00001"]
    assert record["status"] == "candidate"
    assert record["evidence"]["task_ids"] == ["cad-seed-010"]
    assert record["evidence"]["refs"] == ["failed_checks.volume"]
    assert record["applicability"]["operations"] == ["cut"]
    assert record["parametric"] is True
    assert text == after


def test_task_specific_numbers_are_flagged(store):
    before = initial_playbook_text()
    content = "For a 60x40x10 box the volume is 24000.0"
    after = _playbook(
        ("CAD_VALIDATION_RULES", _bullet("cvr-00001", content)),
        sections=tuple(CAD_SECTIONS),
    )
    store.apply_curator_output(
        playbook_before=before,
        playbook_after=after,
        operations=[_add_operation(content, section="CAD_VALIDATION_RULES")],
        task_context=json.dumps({"task_id": "t1", "constraints": {"volume": {"target": 24000.0},
                                                                   "bbox_size": {"x": 60.0, "y": 40.0, "z": 10.0}}}),
        step=1,
    )

    record = store.load_meta()["cvr-00001"]
    assert record["parametric"] is False
    assert 24000.0 in record["task_specific_numbers"]


def test_duplicate_addition_is_dropped_and_evidence_merged(store):
    before = initial_playbook_text()
    first = (
        "When cutting a through slot, extrude the cutter symmetrically about the sketch plane "
        "or translate it before cutting"
    )
    after_one = _playbook(
        ("CAD_FEATURE_STRATEGIES", _bullet("cfs-00001", first)), sections=tuple(CAD_SECTIONS)
    )
    text, _ = store.apply_curator_output(
        playbook_before=before,
        playbook_after=after_one,
        operations=[_add_operation(first)],
        task_context=json.dumps({"task_id": "task-A"}),
        step=1,
    )

    second = (
        "When cutting a through slot, extrude the cutter symmetric about the sketch plane "
        "or translate it before cutting"
    )
    after_two = text.replace(
        "## CAD_FEATURE_STRATEGIES\n",
        f"## CAD_FEATURE_STRATEGIES\n\n{_bullet('cfs-00002', second)}",
    )
    final_text, summary = store.apply_curator_output(
        playbook_before=text,
        playbook_after=after_two,
        operations=[_add_operation(second)],
        task_context=json.dumps({"task_id": "task-B"}),
        step=2,
    )

    assert summary["deduped"] == [{"id": "cfs-00002", "duplicate_of": "cfs-00001"}]
    assert "cfs-00002" not in final_text
    meta = store.load_meta()
    assert sorted(meta["cfs-00001"]["evidence"]["task_ids"]) == ["task-A", "task-B"]
    # two independent tasks confirm it -> promoted
    assert meta["cfs-00001"]["status"] == "stable"
    assert "cfs-00001" in summary["promoted"]


def test_harmful_bullets_are_retired(store):
    before = initial_playbook_text()
    after = _playbook(
        ("CAD_FAILURE_PATTERNS", _bullet("cfp-00001", "always fillet before cutting", harmful=3)),
        sections=tuple(CAD_SECTIONS),
    )
    text, summary = store.apply_curator_output(
        playbook_before=before,
        playbook_after=after,
        operations=[],
        task_context=None,
        step=1,
    )

    assert "cfp-00001" not in text
    assert summary["retired"] == ["cfp-00001"]
    assert store.load_meta()["cfp-00001"]["status"] == "retired"


def test_sections_are_pruned_to_capacity(cad_workdir):
    store = PlaybookStore(
        meta_path=cad_workdir / "meta.jsonl",
        max_entries_per_section=2,
    )
    before = initial_playbook_text()
    after = _playbook(
        ("CAD_CASE_MEMORY", _bullet("ccm-00001", "case one", helpful=1)),
        ("CAD_CASE_MEMORY", _bullet("ccm-00002", "case two", helpful=0)),
        ("CAD_CASE_MEMORY", _bullet("ccm-00003", "case three", helpful=5)),
        sections=tuple(CAD_SECTIONS),
    )
    text, summary = store.apply_curator_output(
        playbook_before=before,
        playbook_after=after,
        operations=[],
        task_context=None,
        step=3,
    )

    assert len(summary["pruned"]) == 1
    assert "ccm-00002" in summary["pruned"]  # lowest helpful, newest
    assert "ccm-00002" not in text
    assert store.load_meta()["ccm-00002"]["status"] == "retired"


def test_audit_trail_is_written(store):
    store.apply_curator_output(
        playbook_before=initial_playbook_text(),
        playbook_after=_playbook(
            ("CAD_FEATURE_STRATEGIES", _bullet("cfs-00001", "symmetrical cutters")),
            sections=tuple(CAD_SECTIONS),
        ),
        operations=[_add_operation("symmetrical cutters")],
        task_context=json.dumps({"task_id": "t1"}),
        step=7,
    )

    lines = store.audit_path.read_text(encoding="utf-8").splitlines()
    records = [json.loads(line) for line in lines]
    assert records[0]["action"] == "add"
    assert records[0]["step"] == 7
    assert records[0]["bullet_id"] == "cfs-00001"


def test_quality_report_joins_playbook_and_meta(store):
    after = _playbook(
        ("CAD_FEATURE_STRATEGIES", _bullet("cfs-00001", "Extrude cutters symmetrically")),
        ("CAD_VALIDATION_RULES", _bullet("cvr-00002", "For a 60x40 plate check volume 24000.0")),
        ("CAD_FAILURE_PATTERNS", _bullet("cfp-00003", "untracked rule")),
        sections=tuple(CAD_SECTIONS),
    )
    store.apply_curator_output(
        playbook_before=initial_playbook_text(),
        playbook_after=after,
        operations=[
            _add_operation("Extrude cutters symmetrically"),
            _add_operation("For a 60x40 plate check volume 24000.0", section="CAD_VALIDATION_RULES"),
        ],
        task_context=json.dumps({"task_id": "t1", "bbox_size": {"x": 60.0, "y": 40.0},
                                 "volume": {"target": 24000.0}}),
        step=1,
    )

    report = store.quality_report(after)

    assert report["entries_total"] == 3
    assert report["by_section"]["CAD_FEATURE_STRATEGIES"] == 1
    assert report["by_status"]["candidate"] == 2
    assert report["by_status"]["untracked"] == 1
    assert report["tracked_entries"] == 2
    assert report["parametric_entries"] == 1
    # rate over tracked entries only: 1 of 2 tracked rules is non-parametric
    assert report["non_parametric_rate"] == pytest.approx(0.5)
    assert report["untracked_bullet_ids"] == ["cfp-00003"]


def test_no_operations_is_a_noop(store):
    before = initial_playbook_text()
    text, summary = store.apply_curator_output(
        playbook_before=before,
        playbook_after=before,
        operations=[],
        task_context=None,
        step=1,
    )

    assert text == before
    assert summary["added"] == []
    assert store.load_meta() == {}


# ---------------------------------------------------------------------------
# ablations (Phase 7B)
# ---------------------------------------------------------------------------
def test_ablate_applicability_stores_empty_applicability(cad_workdir):
    store = PlaybookStore(
        meta_path=cad_workdir / "meta.jsonl",
        ablate_applicability=True,
    )
    after = _playbook(
        ("CAD_FEATURE_STRATEGIES", _bullet("cfs-00001", "Extrude cutters symmetrically")),
        sections=tuple(CAD_SECTIONS),
    )
    store.apply_curator_output(
        playbook_before=initial_playbook_text(),
        playbook_after=after,
        operations=[_add_operation("Extrude cutters symmetrically")],
        task_context=json.dumps({"task_id": "t1"}),
        step=1,
    )

    record = store.load_meta()["cfs-00001"]
    assert record["applicability"] == {}
    assert record["type"] == "feature_strategy"  # everything else is still stored


def test_ablate_curation_passes_keeps_duplicates_and_skips_promotion(cad_workdir):
    store = PlaybookStore(
        meta_path=cad_workdir / "meta.jsonl",
        ablate_curation_passes=True,
    )
    content = "Extrude cutters symmetrically for through features"
    first = _playbook(
        ("CAD_FEATURE_STRATEGIES", _bullet("cfs-00001", content)), sections=tuple(CAD_SECTIONS)
    )
    text, _ = store.apply_curator_output(
        playbook_before=initial_playbook_text(),
        playbook_after=first,
        operations=[_add_operation(content)],
        task_context=json.dumps({"task_id": "task-A"}),
        step=1,
    )

    second = text.replace(
        "## CAD_FEATURE_STRATEGIES\n",
        f"## CAD_FEATURE_STRATEGIES\n\n{_bullet('cfs-00002', content)}",
    )
    final_text, summary = store.apply_curator_output(
        playbook_before=text,
        playbook_after=second,
        operations=[_add_operation(content)],
        task_context=json.dumps({"task_id": "task-B"}),
        step=2,
    )

    assert "cfs-00002" in final_text          # no dedup
    assert summary["deduped"] == []
    meta = store.load_meta()
    assert meta["cfs-00001"]["status"] == "candidate"   # no promotion
    assert meta["cfs-00002"]["status"] == "candidate"
