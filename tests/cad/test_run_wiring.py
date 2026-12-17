"""Wiring tests for the Phase 3 entry point: no LLM calls, no network."""

import json
from pathlib import Path

import pytest

from eval.cad.baselines import NoOpCurator, NoOpReflector
from eval.cad.prompts.cad_generator import CAD_GENERATOR_PROMPT
from eval.cad.run import (
    PLAYBOOK_MODES,
    load_profile,
    preprocess_data,
    resolve_initial_playbook,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
PROFILE = REPO_ROOT / "configs" / "llm" / "deepseek_flash_high.json"
DATA_CONFIG = REPO_ROOT / "eval" / "cad" / "data" / "cad_config.json"


def test_profile_pins_generation_settings():
    profile = load_profile(PROFILE)

    assert profile["api_provider"] == "deepseek"
    assert profile["generator_model"] == profile["reflector_model"] == profile["curator_model"]
    assert profile["temperature"] == 0.0
    assert profile["extra_body"] == {
        "thinking": {"type": "enabled"},
        "reasoning_effort": "high",
    }
    assert profile["max_tokens"] >= 4096


def test_cad_prompt_has_four_positional_fields_in_generator_order():
    rendered = CAD_GENERATOR_PROMPT.format("<PLAYBOOK>", "<REFLECTION>", "<QUESTION>", "<CONTEXT>")

    assert "<PLAYBOOK>" in rendered
    assert "<REFLECTION>" in rendered
    assert "<QUESTION>" in rendered
    assert "<CONTEXT>" in rendered
    # the hard contract the executor enforces
    for token in ("result", "cadquery", "millimetres", "JSON"):
        assert token in rendered


def test_preprocess_eval_only_returns_ace_contract_samples(cad_workdir):
    train, val, test, processor = preprocess_data(
        task_name="cad_seed",
        data_config=DATA_CONFIG,
        mode="eval_only",
        limit=2,
        run_root=cad_workdir,
        timeout_s=60.0,
        verify_roundtrip=False,
    )

    assert train is None and val is None
    assert len(test) == 2
    for sample in test:
        assert set(sample) >= {"context", "question", "target"}
        payload = json.loads(sample["target"])
        assert payload["task_id"]
        assert payload["constraints"]
        assert payload["output_format"] == "step"
        # private metadata must not be visible to the model
        assert "_reference_faces" not in sample["context"]


def test_preprocess_offline_returns_three_splits(cad_workdir):
    train, val, test, processor = preprocess_data(
        task_name="cad_seed",
        data_config=DATA_CONFIG,
        mode="offline",
        limit=1,
        run_root=cad_workdir,
        timeout_s=60.0,
        verify_roundtrip=False,
    )

    assert len(train) == 1 and len(val) == 1 and len(test) == 1


def test_preprocess_rejects_unknown_task(cad_workdir):
    with pytest.raises(KeyError):
        preprocess_data(
            task_name="does_not_exist",
            data_config=DATA_CONFIG,
            mode="eval_only",
            limit=1,
            run_root=cad_workdir,
            timeout_s=60.0,
            verify_roundtrip=False,
        )


def test_seed_dataset_splits_cover_expected_ids():
    config = json.loads(DATA_CONFIG.read_text(encoding="utf-8"))["cad_seed"]

    ids = {}
    for split, key in (("train", "train_data"), ("val", "val_data"), ("test", "test_data")):
        path = REPO_ROOT / config[key]
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
        ids[split] = {row["task_id"] for row in rows}

    assert len(ids["train"]) == 18
    assert len(ids["val"]) == 9
    assert len(ids["test"]) == 9
    assert not (ids["train"] & ids["test"])
    assert not (ids["train"] & ids["val"])


def test_seed_tasks_have_kernel_ground_truth():
    config = json.loads(DATA_CONFIG.read_text(encoding="utf-8"))["cad_seed"]
    path = REPO_ROOT / config["train_data"]
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]

    for row in rows:
        assert row["constraints"]["volume"]["target"] > 0
        assert row["constraints"]["bbox_size"]["x"] > 0
        assert row["metadata"]["ground_truth_method"].startswith("cadquery")


# ---------------------------------------------------------------------------
# Phase 6: baseline switches
# ---------------------------------------------------------------------------
def test_playbook_modes_resolve_to_distinct_sources():
    assert resolve_initial_playbook("none") is None
    assert resolve_initial_playbook("static").endswith("cad_static_rules.txt")
    assert resolve_initial_playbook("retrieved").endswith("cad_retrieved_notes.txt")
    assert resolve_initial_playbook("evolved").endswith("cad_seed_initial.txt")
    assert resolve_initial_playbook("evolved", explicit_path="custom.txt") == "custom.txt"
    assert resolve_initial_playbook("retrieved", retrieved_path="notes.txt") == "notes.txt"

    with pytest.raises(ValueError):
        resolve_initial_playbook("bogus")


def test_all_baseline_playbooks_exist_and_have_cad_sections():
    from eval.cad.playbook import CAD_SECTIONS

    for mode in PLAYBOOK_MODES:
        path = resolve_initial_playbook(mode)
        if path is None:
            continue
        text = Path(path).read_text(encoding="utf-8-sig")
        assert text.strip()
        if mode in ("evolved", "static"):
            for section in CAD_SECTIONS:
                assert f"## {section}" in text, (mode, section)


def test_noop_agents_never_change_the_playbook():
    reflector = NoOpReflector()
    curator = NoOpCurator()

    reflection, tags, _ = reflector.reflect(question="q", call_id="c1")
    playbook = "## CAD_CASE_MEMORY\n"
    updated, next_id, operations, _ = curator.curate(
        current_playbook=playbook, next_global_id=7
    )

    assert reflection == "(empty)"
    assert tags == []
    assert updated == playbook
    assert next_id == 7
    assert operations == []
    assert reflector.reflection_stats()["reflections"] == 0
    assert curator.quality_report(playbook)["entries_total"] == 0


def test_text_feedback_mode_returns_official_sentence(cad_workdir):
    from eval.cad.data_processor import DataProcessor

    processor = DataProcessor(
        task_name="cad_seed", run_root=str(cad_workdir / "runs"), feedback_mode="text"
    )
    sample = preprocess_data(
        task_name="cad_seed",
        data_config=DATA_CONFIG,
        mode="eval_only",
        limit=1,
        run_root=cad_workdir / "prep",
        timeout_s=60.0,
        verify_roundtrip=False,
    )[2][0]

    text = processor.build_environment_feedback(
        question=sample["question"],
        prediction="result = 1",
        target=sample["target"],
        is_correct=False,
    )

    assert text == "Predicted answer does not match ground truth"
    # no CAD run was needed to produce the text-mode feedback
    assert processor.stats()["executions"] == 0


def test_unknown_feedback_mode_is_rejected(cad_workdir):
    from eval.cad.data_processor import DataProcessor

    with pytest.raises(ValueError):
        DataProcessor(task_name="x", run_root=str(cad_workdir), feedback_mode="bogus")


def test_dataset_splits_and_families_are_tagged():
    config = json.loads(DATA_CONFIG.read_text(encoding="utf-8"))["cad_seed"]

    counts = {}
    families = set()
    for split, key in (("train", "train_data"), ("val", "val_data"), ("test", "test_data")):
        path = REPO_ROOT / config[key]
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
        counts[split] = len(rows)
        for row in rows:
            families.add(row["metadata"]["family"])

    assert counts == {"train": 18, "val": 9, "test": 9}
    assert {"basic", "hole", "fillet", "cut", "combo", "shell", "loft", "multi_body", "interaction"} <= families


def test_next_global_id_after_existing_playbook():
    from eval.cad.run import next_global_id_after

    text = "## CAD_X\n\n[cfp-00001] helpful=0 harmful=0 :: a\n[cvr-00035] helpful=1 harmful=0 :: b\n"
    assert next_global_id_after(text) == 36
    assert next_global_id_after("") == 1
