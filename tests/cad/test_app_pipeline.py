"""App-layer tests (no LLM, no CAD execution)."""

import json
from pathlib import Path

import pytest

from app import pipeline

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_parse_generation_reads_final_answer_from_json():
    response = json.dumps(
        {
            "reasoning": "box",
            "plan": [{"segment": 1, "goal": "base", "operation": "box"}],
            "bullet_ids": ["cdr-00001"],
            "final_answer": 'import cadquery as cq\nresult = cq.Workplane("XY").box(10, 20, 5)\n',
        }
    )

    parsed = pipeline.parse_generation(response)

    assert "box(10, 20, 5)" in parsed["program"]
    assert parsed["reasoning"] == "box"
    assert parsed["bullet_ids"] == ["cdr-00001"]
    assert parsed["plan"][0]["operation"] == "box"


def test_parse_generation_handles_fenced_json_and_fallback():
    fenced = '```json\n{"reasoning": "r", "final_answer": "result = 1"}\n```'
    assert pipeline.parse_generation(fenced)["program"] == "result = 1"

    fallback = 'some text "final_answer": "import cadquery as cq\\nresult = thing()" trailing'
    assert "thing()" in pipeline.parse_generation(fallback)["program"]

    assert pipeline.parse_generation("")["program"] == ""


def test_next_global_id_uses_highest_suffix():
    text = "## CAD_DESIGN_RULES\n\n[cdr-00007] helpful=0 harmful=0 :: a\n[cfs-00012] helpful=0 harmful=0 :: b\n"
    assert pipeline._next_global_id(text) == 13


def test_ensure_state_is_confined_to_state_dir(cad_workdir):
    state_dir = cad_workdir / "state"
    paths = pipeline.ensure_state(state_dir)

    assert paths["playbook"].exists()
    assert paths["runs"].is_dir()
    assert paths["playbook"].read_text(encoding="utf-8").strip() != ""
    # nothing is written outside the state dir
    assert not (cad_workdir / "playbook.txt").exists()


def test_load_playbook_summary_reports_entries_and_sections(cad_workdir):
    state_dir = cad_workdir / "state"
    paths = pipeline.ensure_state(state_dir)
    paths["playbook"].write_text(
        "## CAD_DESIGN_RULES\n\n[cdr-00001] helpful=1 harmful=0 :: rule one\n",
        encoding="utf-8",
    )

    summary = pipeline.load_playbook_summary(state_dir)

    assert summary["entries_total"] == 1
    assert summary["sections"] == {"CAD_DESIGN_RULES": 1}
    assert summary["entries"][0]["content"] == "rule one"


def test_seed_playbook_is_available_in_repo():
    seed = REPO_ROOT / "app" / "seed" / "playbook.txt"
    assert seed.exists()
    assert "## CAD_" in seed.read_text(encoding="utf-8")


def _seed_history(state_dir, run_id, workdir, llm_dir):
    paths = pipeline.ensure_state(state_dir)
    paths["index"].write_text(
        json.dumps({"run_id": run_id, "instruction": "x", "workdir": str(workdir),
                    "llm_log_dir": str(llm_dir)}) + "\n",
        encoding="utf-8",
    )
    (paths["runs"] / f"app-{run_id}").mkdir(parents=True, exist_ok=True)
    return paths


def test_delete_run_removes_files_and_index_but_keeps_playbook(cad_workdir):
    state_dir = cad_workdir / "state"
    run_id = "20260101-000000-abcdef"
    workdir = cad_workdir / "state" / "runs" / f"app-{run_id}" / "abcd1234"
    workdir.mkdir(parents=True)
    (workdir / "program.py").write_text("result = 1\n", encoding="utf-8")
    llm_dir = cad_workdir / "state" / "llm_logs" / run_id
    llm_dir.mkdir(parents=True)
    (llm_dir / "generator_x.json").write_text("{}", encoding="utf-8")
    paths = _seed_history(state_dir, run_id, workdir, llm_dir)
    playbook_before = paths["playbook"].read_text(encoding="utf-8")

    result = pipeline.delete_run(run_id, state_dir)

    assert result["deleted"] is True
    assert result["remaining"] == 0
    assert not workdir.exists()
    assert not (paths["runs"] / f"app-{run_id}").exists()
    assert not llm_dir.exists()
    assert paths["index"].read_text(encoding="utf-8").strip() == ""
    # the experience gained from the run is kept
    assert paths["playbook"].read_text(encoding="utf-8") == playbook_before


def test_delete_run_never_deletes_outside_state(cad_workdir):
    state_dir = cad_workdir / "state"
    outside = cad_workdir / "outside" / "keep.txt"
    outside.parent.mkdir(parents=True)
    outside.write_text("do not delete", encoding="utf-8")
    run_id = "20260101-000000-outside"
    paths = _seed_history(state_dir, run_id, outside.parent, cad_workdir / "outside_logs")

    pipeline.delete_run(run_id, state_dir)

    assert outside.exists()
    assert paths["index"].read_text(encoding="utf-8").strip() == ""


def test_delete_unknown_run_raises(cad_workdir):
    import pytest

    state_dir = cad_workdir / "state"
    pipeline.ensure_state(state_dir)
    with pytest.raises(KeyError):
        pipeline.delete_run("no-such-run", state_dir)


class _FakeProcessor:
    def __init__(self, *args, **kwargs):
        self.workdir = Path(kwargs.get("run_root") or ".") / "fake"

    def process_task_data(self, tasks):
        return [{"question": "q", "context": "c", "target": "t"}]

    def answer_is_correct(self, program, target):
        return program == "GOOD"

    def evidence_for(self, program, target):
        ok = program == "GOOD"
        return {
            "status": "success" if ok else "kernel_operation_failed",
            "failure_type": None if ok else "kernel_operation_failed",
            "report": {"shape": {}, "topology": {}},
            "constraints": {"passed": ok, "checks": [], "failed_checks": [] if ok else ["volume"]},
            "workdir": str(self.workdir),
            "step_path": None,
            "roundtrip": None,
        }


def _fake_reflector_cls(log):
    class _FakeReflector:
        def __init__(self, *args, **kwargs):
            pass

        def reflect(self, **kwargs):
            log.append("reflect")
            payload = {"reasoning": "r", "observations": [], "lessons": [],
                       "recommended_delta": [], "bullet_tags": []}
            return json.dumps(payload), [], {"prompt_num_tokens": 3, "response_num_tokens": 2}

    return _FakeReflector


def _fake_curator_cls(log):
    class _FakeCurator:
        def __init__(self, *args, **kwargs):
            pass

        def curate(self, current_playbook, recent_reflection, **kwargs):
            log.append("curate")
            operations = [{"id": "cfs-99999", "type": "add", "section": "CAD_FEATURE_STRATEGIES",
                           "content": "test rule"}]
            return current_playbook, 1, operations, {}

        def quality_report(self, playbook):
            return {"entries_total": 1, "non_parametric_rate": 0.0}

    return _FakeCurator


def test_generate_and_adapt_retries_with_reflection_then_succeeds(cad_workdir, monkeypatch):
    state_dir = cad_workdir / "state"
    calls = {"gen": 0, "reflections": [], "log": []}

    class _FakeGenerator:
        def __init__(self, *args, **kwargs):
            pass

        def generate(self, **kwargs):
            calls["gen"] += 1
            calls["reflections"].append(kwargs.get("reflection"))
            program = "BAD" if calls["gen"] == 1 else "GOOD"
            payload = {"reasoning": "r", "plan": [], "bullet_ids": [],
                       "final_answer": program}
            return json.dumps(payload), [], {"prompt_num_tokens": 2, "response_num_tokens": 1}

    monkeypatch.setattr(pipeline.utils, "initialize_clients", lambda provider: (None, None, None))
    monkeypatch.setattr(pipeline, "DataProcessor", _FakeProcessor)
    monkeypatch.setattr(pipeline, "Generator", _FakeGenerator)
    monkeypatch.setattr(pipeline, "CadReflector", _fake_reflector_cls(calls["log"]))
    monkeypatch.setattr(pipeline, "CadCurator", _fake_curator_cls(calls["log"]))

    record = pipeline.generate_and_adapt("make a plate", adapt=True, state_dir=state_dir,
                                         max_attempts=3)

    assert calls["gen"] == 2
    assert record["attempts_used"] == 2
    assert record["max_attempts"] == 3
    assert record["is_correct"] is True
    assert len(record["attempts"]) == 2
    assert record["attempts"][0]["is_correct"] is False
    assert record["attempts"][1]["is_correct"] is True
    assert calls["reflections"][0] == "(empty)"
    assert calls["reflections"][1] != "(empty)"
    assert calls["log"].count("reflect") == 2
    assert calls["log"].count("curate") == 2
    assert record["playbook"]["operations"]


def test_generate_and_adapt_exhausts_attempts_and_marks_failure(cad_workdir, monkeypatch):
    state_dir = cad_workdir / "state"
    calls = {"gen": 0, "log": []}

    class _FakeGenerator:
        def __init__(self, *args, **kwargs):
            pass

        def generate(self, **kwargs):
            calls["gen"] += 1
            payload = {"reasoning": "r", "plan": [], "bullet_ids": [],
                       "final_answer": "BAD"}
            return json.dumps(payload), [], {}

    monkeypatch.setattr(pipeline.utils, "initialize_clients", lambda provider: (None, None, None))
    monkeypatch.setattr(pipeline, "DataProcessor", _FakeProcessor)
    monkeypatch.setattr(pipeline, "Generator", _FakeGenerator)
    monkeypatch.setattr(pipeline, "CadReflector", _fake_reflector_cls(calls["log"]))
    monkeypatch.setattr(pipeline, "CadCurator", _fake_curator_cls(calls["log"]))

    record = pipeline.generate_and_adapt("make a mug", adapt=True, state_dir=state_dir,
                                         max_attempts=2)

    assert calls["gen"] == 2
    assert record["attempts_used"] == 2
    assert record["is_correct"] is False
    assert "已尝试 2 次仍未通过" in (record["hint"] or "")


def test_generate_and_adapt_without_adaptation_still_retries(cad_workdir, monkeypatch):
    state_dir = cad_workdir / "state"
    calls = {"gen": 0, "reflections": []}

    class _FakeGenerator:
        def __init__(self, *args, **kwargs):
            pass

        def generate(self, **kwargs):
            calls["gen"] += 1
            calls["reflections"].append(kwargs.get("reflection"))
            payload = {"reasoning": "r", "plan": [], "bullet_ids": [],
                       "final_answer": "BAD" if calls["gen"] == 1 else "GOOD"}
            return json.dumps(payload), [], {}

    monkeypatch.setattr(pipeline.utils, "initialize_clients", lambda provider: (None, None, None))
    monkeypatch.setattr(pipeline, "DataProcessor", _FakeProcessor)
    monkeypatch.setattr(pipeline, "Generator", _FakeGenerator)

    record = pipeline.generate_and_adapt("make a plate", adapt=False, state_dir=state_dir,
                                         max_attempts=2)

    assert calls["gen"] == 2
    assert record["is_correct"] is True
    assert record["playbook"] == {"enabled": False}
    assert "Previous attempt failed" in (calls["reflections"][1] or "")


def test_hint_mentions_attempts_only_after_repeated_failure():
    assert pipeline._hint_for("kernel_operation_failed", False, "p", False, 3).startswith(
        "已尝试 3 次仍未通过"
    )
    assert pipeline._hint_for("success", False, "p", True, 3) is None


def test_find_seed_prefers_committed_snapshot_over_results(cad_workdir, monkeypatch):
    """After the FutureCAD adoption app/seed is canonical; results/ is only a fallback."""
    fake_root = cad_workdir / "fake_root"
    seed = fake_root / "app" / "seed" / "playbook.txt"
    seed.parent.mkdir(parents=True)
    seed.write_text("## CAD_X\n\n[cfp-00001] helpful=1 harmful=0 :: seed\n", encoding="utf-8")
    fallback = fake_root / "results" / "experiment_clean20" / "B4" / "r1" / "adapt" / "ace_run_x" / "final_playbook.txt"
    fallback.parent.mkdir(parents=True)
    fallback.write_text("## CAD_X\n\n[cfp-00002] helpful=1 harmful=0 :: old result\n", encoding="utf-8")
    monkeypatch.setattr(pipeline, "ROOT", fake_root)

    assert pipeline.find_seed_playbook() == seed
    seed.unlink()
    assert pipeline.find_seed_playbook() == fallback
