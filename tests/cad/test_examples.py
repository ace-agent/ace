"""Guards for the files that ship with the repo: example tasks and the LLM profile."""

import json
from pathlib import Path

import pytest

from cadkit.task_schema import CadTask, load_tasks, parse_target

REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLE_TASKS = REPO_ROOT / "examples" / "cad" / "tasks"
EXAMPLE_PROGRAMS = REPO_ROOT / "examples" / "cad" / "programs"
LLM_PROFILE = REPO_ROOT / "configs" / "llm" / "deepseek_flash_high.json"

EXPECTED_TASK_IDS = {"cad-box-001", "cad-fillet-001", "cad-hole-001", "cad-fillet-hole-001"}


def test_every_example_task_is_valid():
    task_files = sorted(EXAMPLE_TASKS.glob("*.json"))
    assert task_files, f"no example tasks found under {EXAMPLE_TASKS}"

    ids = set()
    for path in task_files:
        tasks = load_tasks(path)  # schema validation happens here
        for task in tasks:
            ids.add(task.task_id)
            sample = task.to_sample()
            payload = parse_target(sample["target"])
            assert payload["task_id"] == task.task_id
            assert payload["constraints"] == task.constraints

    assert ids == EXPECTED_TASK_IDS


def test_example_programs_assign_result_and_pass_policy():
    from cadkit.sandbox import check_program_source

    programs = sorted(EXAMPLE_PROGRAMS.glob("*.py"))
    assert programs

    for path in programs:
        source = path.read_text(encoding="utf-8")
        assert "result" in source, f"{path.name} must assign a variable named 'result'"
        assert check_program_source(source) == [], f"{path.name} violates the program policy"


def test_llm_profile_pins_model_and_thinking_settings():
    profile = json.loads(LLM_PROFILE.read_text(encoding="utf-8"))

    assert profile["api_provider"] == "deepseek"
    for role in ("generator_model", "reflector_model", "curator_model"):
        assert profile[role] == "deepseek-flash"
    assert profile["temperature"] == 0.0
    assert profile["extra_body"]["thinking"] == {"type": "enabled"}
    assert profile["extra_body"]["reasoning_effort"] == "high"
    assert profile["max_tokens"] >= 4096


def test_demo_case_table_covers_all_example_tasks():
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "demo_executor", REPO_ROOT / "examples" / "cad" / "demo_executor.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    task_files = {path.name for path in EXAMPLE_TASKS.glob("*.json")}
    used = {Path(task_rel).name for task_rel, _ in module.CASES}

    assert used == task_files
    for _, program_rel in module.CASES:
        assert (REPO_ROOT / "examples" / "cad" / program_rel).exists()


@pytest.mark.parametrize("task_id", sorted(EXPECTED_TASK_IDS))
def test_example_task_has_ground_truth_metadata(task_id):
    tasks = []
    for path in EXAMPLE_TASKS.glob("*.json"):
        tasks.extend(load_tasks(path))

    task = next(t for t in tasks if t.task_id == task_id)
    assert isinstance(task, CadTask)
    assert task.metadata.get("license")
    assert task.metadata.get("ground_truth_method")
    assert task.constraints.get("expected_solid_count") == 1
