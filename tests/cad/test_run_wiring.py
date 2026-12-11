"""Wiring tests for the Phase 3 entry point: no LLM calls, no network."""

import json
from pathlib import Path

import pytest

from eval.cad.prompts.cad_generator import CAD_GENERATOR_PROMPT
from eval.cad.run import load_profile, preprocess_data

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

    assert len(ids["train"]) == 6
    assert len(ids["val"]) == 3
    assert len(ids["test"]) == 3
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
