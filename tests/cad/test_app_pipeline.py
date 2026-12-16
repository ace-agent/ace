"""App-layer tests (no LLM, no CAD execution)."""

import json
from pathlib import Path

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
