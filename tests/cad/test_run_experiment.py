"""Experiment matrix runner tests (no API calls)."""

import importlib.util
import json
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]


def _load_runner():
    spec = importlib.util.spec_from_file_location(
        "run_experiment", REPO_ROOT / "scripts" / "run_experiment.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


runner = _load_runner()


def test_every_group_has_switches_and_adapting_groups_are_consistent():
    for group in runner.GROUPS:
        switches = runner.group_switches(group)
        assert "--playbook-mode" in switches
        assert "--feedback-mode" in switches
        assert "--grading-mode" in switches

    assert runner.ADAPTING_GROUPS == {"B3", "B4", "A2", "A3", "A4"}
    assert runner.GROUPS["B0"]["no_reflection"] is True
    assert runner.GROUPS["B0"]["playbook_mode"] == "none"
    assert runner.GROUPS["B4"]["feedback_mode"] == "evidence"


def test_group_switches_encode_the_ablations():
    assert "--no-reflection" in runner.group_switches("B0")
    assert "--no-reflection" in runner.group_switches("B2")
    assert "--no-reflection" not in runner.group_switches("B4")
    assert "--ablate-applicability" in runner.group_switches("A2")
    assert "--ablate-curation-passes" in runner.group_switches("A3")
    switches = runner.group_switches("A4")
    assert switches[switches.index("--grading-mode") + 1] == "execution"

    with pytest.raises(KeyError):
        runner.group_switches("B9")


def test_b0_does_not_adapt_but_has_an_eval_phase(cad_workdir):
    commands = runner.build_commands(
        group="B0", repeat=1, out=cad_workdir, python="py",
        adapt_config=cad_workdir / "adapt.json",
        test_config=cad_workdir / "test.json",
        test_task_name="generated", limit=5, max_tokens=32768, playbook=None,
    )

    assert "adapt" not in commands
    assert "--mode" in commands["eval"]
    assert commands["eval"][commands["eval"].index("--mode") + 1] == "eval_only"
    assert "--no-reflection" in commands["eval"]


def test_adapting_group_gets_adapt_then_eval_with_playbook(cad_workdir):
    playbook = cad_workdir / "playbook.txt"
    playbook.write_text("## CAD_DESIGN_RULES\n", encoding="utf-8")

    with_playbook = runner.build_commands(
        group="B4", repeat=2, out=cad_workdir, python="py",
        adapt_config=cad_workdir / "adapt.json",
        test_config=cad_workdir / "test.json",
        test_task_name="generated", limit=10, max_tokens=32768, playbook=playbook,
    )

    assert with_playbook["adapt"][with_playbook["adapt"].index("--mode") + 1] == "offline"
    assert "--initial_playbook_path" in with_playbook["eval"]
    assert str(playbook) in with_playbook["eval"]


def test_write_adapt_config_drops_test_split(cad_workdir):
    source = cad_workdir / "generated_config.json"
    source.write_text(
        json.dumps({"generated": {"train_data": "a", "val_data": "b", "test_data": "c"}}),
        encoding="utf-8",
    )

    path = runner.write_adapt_config(source, cad_workdir / "cfg", "generated")
    config = json.loads(path.read_text(encoding="utf-8"))

    assert config["generated"] == {"train_data": "a", "val_data": "b"}


def test_find_playbook_prefers_final(cad_workdir):
    run_dir = cad_workdir / "adapt" / "ace_run_20260101_000000_generated_offline"
    run_dir.mkdir(parents=True)
    (run_dir / "best_playbook.txt").write_text("best", encoding="utf-8")
    (run_dir / "final_playbook.txt").write_text("final", encoding="utf-8")

    assert runner.find_playbook(cad_workdir / "adapt").name == "final_playbook.txt"


def test_summarize_builds_markdown_with_mean_and_std():
    results = [
        {"group": "B0", "repeat": 1, "metrics": {"constraint_satisfaction_rate": 0.2,
                                                 "program_execution_success_rate": 0.5,
                                                 "valid_shape_rate": 1.0,
                                                 "non_parametric_entry_rate": 0.0,
                                                 "llm_calls": 10, "prompt_tokens": 100,
                                                 "completion_tokens": 50, "executions": 10}},
        {"group": "B0", "repeat": 2, "metrics": {"constraint_satisfaction_rate": 0.4,
                                                 "program_execution_success_rate": 0.5,
                                                 "valid_shape_rate": 1.0,
                                                 "non_parametric_entry_rate": 0.0,
                                                 "llm_calls": 10, "prompt_tokens": 100,
                                                 "completion_tokens": 50, "executions": 10}},
        {"group": "B4", "repeat": 1, "metrics": {"constraint_satisfaction_rate": 0.8,
                                                 "program_execution_success_rate": 0.9,
                                                 "valid_shape_rate": 1.0,
                                                 "non_parametric_entry_rate": 0.0,
                                                 "llm_calls": 30, "prompt_tokens": 300,
                                                 "completion_tokens": 200, "executions": 10}},
    ]

    summary = runner.summarize(results)

    assert summary["groups"]["B0"]["constraint_satisfaction_rate_mean"] == pytest.approx(0.3)
    assert summary["groups"]["B0"]["constraint_satisfaction_rate_std"] == pytest.approx(
        0.1414, abs=1e-3
    )
    assert "| B4 | 1 |" in summary["markdown"]
    assert "0.800 ± 0.000" in summary["markdown"]
