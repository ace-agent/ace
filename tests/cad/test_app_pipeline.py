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
