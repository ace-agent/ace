"""Closed-loop demo helpers (no API calls) and baseline switches."""

import importlib.util
import json
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]


def _load_demo_module():
    spec = importlib.util.spec_from_file_location(
        "demo_closed_loop", REPO_ROOT / "scripts" / "demo_closed_loop.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


demo = _load_demo_module()


# ---------------------------------------------------------------------------
# command construction
# ---------------------------------------------------------------------------
def test_phase_commands_use_separate_directories(cad_workdir):
    commands = demo.build_phase_commands(
        python="py",
        data_config=cad_workdir / "cfg.json",
        out=cad_workdir / "out",
        limit_train=3,
        limit_test=2,
        max_num_rounds=1,
    )

    assert set(commands) == {"adapt", "v0", "v1"}
    assert commands["adapt"][:3] == ["py", "-m", "eval.cad.run"]
    assert "offline" in commands["adapt"]
    assert "eval_only" in commands["v0"]
    assert "eval_only" in commands["v1"]

    # v0 evaluates the empty template, v1 is filled in only after adaptation
    assert str(demo.TEMPLATE_PLAYBOOK) in commands["v0"]
    assert "<V1_PLAYBOOK>" in commands["v1"]

    # each phase writes into its own directory (no shared CAD cache)
    assert str(cad_workdir / "out" / "adapt") in commands["adapt"]
    assert str(cad_workdir / "out" / "test_v0") in commands["v0"]
    assert str(cad_workdir / "out" / "test_v1") in commands["v1"]

    # different task keys: adapt config is train/val-only, evals use the full config
    assert commands["adapt"][commands["adapt"].index("--task_name") + 1] == demo.ADAPT_TASK_NAME
    assert commands["v0"][commands["v0"].index("--task_name") + 1] == "cad_seed"


def test_write_adapt_config_is_train_val_only(cad_workdir):
    path = demo.write_adapt_config(cad_workdir)

    config = json.loads(path.read_text(encoding="utf-8"))
    assert demo.ADAPT_TASK_NAME in config
    entry = config[demo.ADAPT_TASK_NAME]
    assert "train_data" in entry and "val_data" in entry
    assert "test_data" not in entry


# ---------------------------------------------------------------------------
# playbook diff
# ---------------------------------------------------------------------------
def test_diff_lists_new_bullets_with_metadata():
    from eval.cad.playbook import initial_playbook_text

    v0 = initial_playbook_text()
    v1 = v0.replace(
        "## CAD_FEATURE_STRATEGIES\n",
        "## CAD_FEATURE_STRATEGIES\n\n"
        "[cfs-00001] helpful=0 harmful=0 :: Extrude cutters symmetrically for through features\n",
    )
    meta = {
        "cfs-00001": {
            "id": "cfs-00001",
            "type": "feature_strategy",
            "status": "candidate",
            "confidence": 0.6,
            "parametric": True,
            "applicability": {"operations": ["cut"]},
            "evidence": {"task_ids": ["cad-seed-010"], "refs": ["actual.faces"]},
        }
    }

    markdown = demo.build_playbook_diff(v0, v1, meta)

    assert "# Playbook diff (v0 -> v1)" in markdown
    assert "added: **1**" in markdown
    assert "`cfs-00001` - CAD_FEATURE_STRATEGIES" in markdown
    assert "Extrude cutters symmetrically" in markdown
    assert "type: `feature_strategy`" in markdown
    assert "applicability" in markdown
    assert "cad-seed-010" in markdown


def test_diff_reports_no_change():
    from eval.cad.playbook import initial_playbook_text

    text = initial_playbook_text()
    markdown = demo.build_playbook_diff(text, text, {})

    assert "added: **0**" in markdown
    assert "byte-identical" in markdown


def test_diff_detects_removed_bullets():
    from eval.cad.playbook import initial_playbook_text

    v0 = initial_playbook_text().replace(
        "## CAD_FEATURE_STRATEGIES\n",
        "## CAD_FEATURE_STRATEGIES\n\n[cfs-00001] helpful=0 harmful=0 :: old rule\n",
    )
    v1 = initial_playbook_text()

    markdown = demo.build_playbook_diff(v0, v1, {})

    assert "removed: **1**" in markdown
    assert "## Removed" in markdown
    assert "`cfs-00001`" in markdown


# ---------------------------------------------------------------------------
# locating phase outputs
# ---------------------------------------------------------------------------
def test_latest_run_dir_and_find_playbook(cad_workdir):
    phase = cad_workdir / "adapt"
    older = phase / "ace_run_20260101_000000_demo_offline"
    newer = phase / "ace_run_20260102_000000_demo_offline"
    older.mkdir(parents=True)
    newer.mkdir(parents=True)
    (newer / "final_playbook.txt").write_text("## CAD_DESIGN_RULES\n", encoding="utf-8")

    assert demo.latest_run_dir(phase) == newer
    assert demo.find_playbook(phase) == newer / "final_playbook.txt"
    assert demo.find_playbook(cad_workdir / "missing") is None


def test_load_meta_reads_sidecar(cad_workdir):
    path = cad_workdir / "playbook_meta.jsonl"
    path.write_text(
        '{"id": "cfs-00001", "type": "feature_strategy"}\n\n{"id": "cvr-00002"}\n',
        encoding="utf-8",
    )

    meta = demo.load_meta(path)

    assert set(meta) == {"cfs-00001", "cvr-00002"}
    assert meta["cfs-00001"]["type"] == "feature_strategy"


def test_delta_only_compares_shared_metrics():
    v0 = {"constraint_satisfaction_rate": 0.5, "playbook_entries": 0}
    v1 = {"constraint_satisfaction_rate": 0.75, "playbook_entries": 5}

    delta = demo._delta(v0, v1)

    assert delta["constraint_satisfaction_rate"] == pytest.approx(0.25)
    assert delta["playbook_entries"] == pytest.approx(5.0)
    assert delta["valid_shape_rate"] == 0.0
