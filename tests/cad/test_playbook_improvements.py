"""Automated verification tests for the 3 Playbook & Closed-Loop CAD improvements.

Written with ``unittest.TestCase`` so the suite runs cleanly in both
``E:\\Anaconda\\envs\\cad_agent\\python.exe -m unittest`` (with real CadQuery)
and ``pytest``.
"""

from __future__ import annotations

import json
import shutil
import sys
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from ace.core import Curator, Generator  # noqa: E402
from eval.cad.curator import CadCurator  # noqa: E402
from eval.cad.generator import CadGenerator  # noqa: E402
from eval.cad.noise_filter import (  # noqa: E402
    MAX_RULE_CHARS,
    MAX_RULE_SENTENCES,
    classify_playbook_noise,
    compact_rule_text,
    is_harness_noise_execution,
)
from eval.cad.playbook import (  # noqa: E402
    CAD_SECTIONS,
    PlaybookStore,
    initial_playbook_text,
    parse_entries,
)
from eval.cad.reflection import validate_reflection  # noqa: E402
from eval.cad.retriever import PlaybookRetriever, extract_task_signals  # noqa: E402
from eval.cad.visual_critic import VisualCritic  # noqa: E402
from scripts.clean_playbook import clean_playbook  # noqa: E402


def _make_workdir() -> Path:
    d = REPO_ROOT / ".scratch" / f"ut-{uuid.uuid4().hex[:8]}"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _bullet(bullet_id: str, content: str, helpful: int = 0, harmful: int = 0) -> str:
    return f"[{bullet_id}] helpful={helpful} harmful={harmful} :: {content}"


def _playbook(*entries, sections=tuple(CAD_SECTIONS)) -> str:
    text = initial_playbook_text(sections)
    for section, line in entries:
        text = text.replace(f"## {section}", f"## {section}\n\n{line}")
    return text


class TestNoiseFilter(unittest.TestCase):
    def test_is_harness_noise_execution(self):
        self.assertTrue(is_harness_noise_execution({"execution": {"status": "syntax_error"}})[0])
        self.assertTrue(is_harness_noise_execution({"execution": {"failure_type": "forbidden_api"}})[0])
        self.assertTrue(
            is_harness_noise_execution({"execution": {"exception_type": "ProgramPolicy"}})[0]
        )
        self.assertTrue(is_harness_noise_execution({}, program="No final answer found")[0])
        self.assertTrue(is_harness_noise_execution({}, program="   ")[0])
        self.assertTrue(
            is_harness_noise_execution({}, program="INCORRECT_DUE_TO_EMPTY_RESPONSE, foo")[0]
        )

        # Real CAD kernel outcomes must NOT be treated as harness noise
        for status in (
            "kernel_operation_failed",
            "runtime_error",
            "null_shape",
            "step_roundtrip_mismatch",
            "success",
        ):
            is_noise, reason = is_harness_noise_execution(
                {"execution": {"status": status, "failure_type": status if status != "success" else None}},
                program="import cadquery as cq\nresult = cq.Workplane('XY').box(10, 10, 10)\n",
            )
            self.assertFalse(is_noise, msg=f"{status} wrongly flagged as noise: {reason}")

        is_noise, _ = is_harness_noise_execution(
            {"execution": {"status": "success", "failure_type": "dimension_mismatch"}},
            program="import cadquery as cq\nresult = cq.Workplane('XY').box(10, 10, 10)\n",
        )
        self.assertFalse(is_noise)

    def test_classify_playbook_noise(self):
        noisy = [
            "No-code payload signature: program holds a sentinel string like No final answer found.",
            "On ProgramPolicy rejection at a harness-level policy gate, do whole-script re-emission.",
            "When a derived constraint extractor causes a false negative of the constraint, keep the build.",
            "Use a triage ladder over actual.* fields and handle any evidence gap.",
        ]
        for text in noisy:
            self.assertIsNotNone(classify_playbook_noise(text), msg=f"missed noise: {text}")

        genuine = [
            "To round internal pocket corners, extrude the rectangular pocket first then apply a 3D fillet.",
            "On a prismatic plate with rounded vertical corners and holes, drill holes last.",
            "For through holes or slots, overshoot the cutter past both outer faces to avoid coplanar boolean failures.",
            "In CadQuery/OCCT, extrude(h) always travels along the workplane's +normal direction.",
            "Check expected volume = X*Y*Z - sum(pocket_area * depth) against measured volume.",
        ]
        for text in genuine:
            self.assertIsNone(classify_playbook_noise(text), msg=f"false positive: {text}")

    def test_compact_rule_text_preserves_decimals_and_calls(self):
        verbose = (
            "Use cq.Workplane with clearance 0.05 mm when cutting through holes, e.g. overshoot both faces. "
            "Always verify solid_count equals 1 after the cut. "
            "Keep fillet radius strictly below half the wall width. "
            "This fourth sentence should be dropped because rules must stay concise. "
            "And this fifth sentence is definitely too long and unnecessary for retrieval."
        )
        compacted, changed = compact_rule_text(verbose)
        self.assertTrue(changed)
        self.assertIn("cq.Workplane", compacted)
        self.assertIn("0.05", compacted)
        self.assertIn("e.g.", compacted)
        self.assertNotIn("fourth sentence", compacted)
        self.assertLessEqual(len(compacted), MAX_RULE_CHARS)

        # Very long single sentence gets cleanly trimmed within MAX_RULE_CHARS
        huge = "When modelling a complex bracket, " + "extrude and cut carefully with proper clearance; " * 15
        trimmed, was_changed = compact_rule_text(huge, max_sentences=MAX_RULE_SENTENCES, max_chars=200)
        self.assertTrue(was_changed)
        self.assertLessEqual(len(trimmed), 200)
        self.assertTrue(trimmed.endswith("."))


class TestReflectionAndCuratorNoiseGate(unittest.TestCase):
    def test_validate_reflection_blocks_syntax_error_brief(self):
        brief = {
            "execution": {"status": "syntax_error", "failure_type": "syntax_error"},
            "evidence_refs": ["execution.status", "execution.failure_type"],
        }
        reflection = {
            "reasoning": "empty output",
            "observations": [{"statement": "syntax error", "evidence_ref": "execution.status"}],
            "hypotheses": [],
            "lessons": [
                {
                    "statement": "Keep cutter radius below half width",
                    "applicability": {"operations": ["fillet"]},
                    "evidence_refs": ["execution.status"],
                    "confidence": 0.6,
                }
            ],
            "recommended_delta": [
                {"section": "common_mistakes_to_avoid", "content": "Emit valid Python"}
            ],
        }
        validated = validate_reflection(reflection, brief, filter_noise=True)
        self.assertTrue(validated["skip_curation"])
        self.assertEqual(validated["lessons"], [])
        self.assertEqual(validated["recommended_delta"], [])
        self.assertGreaterEqual(len(validated["dropped"]), 2)

    def test_validate_reflection_drops_noisy_lessons_but_keeps_kernel_lessons(self):
        brief = {
            "execution": {
                "status": "kernel_operation_failed",
                "failure_type": "kernel_operation_failed",
                "exception_type": "StdFail_NotDone",
            },
            "evidence_refs": ["execution.status", "execution.exception_type"],
        }
        reflection = {
            "lessons": [
                {
                    "statement": "No-code payload signature: re-emit on ProgramPolicy syntax_error",
                    "applicability": {"operations": ["other"]},
                    "evidence_refs": ["execution.status"],
                },
                {
                    "statement": "Keep fillet radius strictly below half the feature width.",
                    "applicability": {"operations": ["fillet"]},
                    "evidence_refs": ["execution.exception_type"],
                },
            ],
            "recommended_delta": [],
        }
        validated = validate_reflection(reflection, brief, filter_noise=True)
        self.assertFalse(validated["skip_curation"])
        self.assertEqual(len(validated["lessons"]), 1)
        self.assertIn("fillet radius", validated["lessons"][0]["statement"])

    def test_playbook_store_rejects_noise_and_compacts_verbose(self):
        workdir = _make_workdir()
        try:
            store = PlaybookStore(
                meta_path=workdir / "meta.jsonl",
                audit_path=workdir / "audit.jsonl",
                filter_noise=True,
                enforce_concise=True,
                max_rule_chars=180,
                max_rule_sentences=2,
            )
            noisy_text = "Handle syntax_error with whole-script re-emission on a policy gate."
            verbose_text = (
                "Overshoot through-hole cutters past both plate faces to avoid coplanar boolean failures. "
                "Verify solid_count remains 1 after cutting. "
                "Also this extra third sentence explains unnecessary history that bloats the playbook context window significantly."
            )
            before = initial_playbook_text()
            after = _playbook(
                ("CAD_FAILURE_PATTERNS", _bullet("cfp-00001", noisy_text)),
                ("CAD_FEATURE_STRATEGIES", _bullet("cfs-00002", verbose_text)),
            )
            ops = [
                {"type": "ADD", "section": "CAD_FAILURE_PATTERNS", "content": noisy_text, "meta": {}},
                {"type": "ADD", "section": "CAD_FEATURE_STRATEGIES", "content": verbose_text, "meta": {}},
            ]
            result_text, summary = store.apply_curator_output(
                playbook_before=before,
                playbook_after=after,
                operations=ops,
                task_context=json.dumps({"task_id": "t1"}),
                step=1,
            )
            self.assertNotIn("cfp-00001", result_text)
            self.assertIn("cfs-00002", result_text)
            self.assertEqual(len(summary["rejected_noise"]), 1)
            self.assertEqual(summary["rejected_noise"][0]["id"], "cfp-00001")
            self.assertEqual(len(summary["compacted"]), 1)
            self.assertEqual(summary["compacted"][0]["id"], "cfs-00002")

            entries = {e["id"]: e for e in parse_entries(result_text)}
            self.assertNotIn("extra third sentence", entries["cfs-00002"]["content"])
            self.assertLessEqual(len(entries["cfs-00002"]["content"]), 180)

            audit_actions = [
                json.loads(line)["action"]
                for line in store.audit_path.read_text(encoding="utf-8").splitlines()
            ]
            self.assertIn("reject_noise", audit_actions)
            self.assertIn("compact", audit_actions)
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

    def test_curator_short_circuits_on_skip_curation(self):
        curator = CadCurator(None, "deepseek", "fake", 256)
        pb = initial_playbook_text()
        with mock.patch.object(Curator, "curate", side_effect=AssertionError("should not call LLM")):
            out_pb, next_id, ops, info = curator.curate(
                current_playbook=pb,
                recent_reflection=json.dumps(
                    {"skip_curation": True, "skip_curation_reason": "harness_failure:syntax_error"}
                ),
                question_context="{}",
                current_step=1,
                total_samples=1,
                token_budget=1000,
                playbook_stats={},
            )
        self.assertEqual(out_pb, pb)
        self.assertEqual(next_id, 1)
        self.assertEqual(ops, [])
        self.assertEqual(info["skipped"], "harness_noise")


class TestRetrieverAndCleaner(unittest.TestCase):
    def test_retriever_bilingual_and_applicability(self):
        pb = _playbook(
            ("CAD_FEATURE_STRATEGIES", _bullet("cfs-00001", "Core rule: drill holes last.", helpful=12)),
            ("CAD_FEATURE_STRATEGIES", _bullet("cfs-00002", "Core rule: overshoot cutters past both faces.", helpful=8)),
            ("CAD_FEATURE_STRATEGIES", _bullet("cfs-00003", "Build revolved axisymmetric parts from a closed half-section wire.")),
            ("CAD_FEATURE_STRATEGIES", _bullet("cfs-00004", "Round pocket vertical corners after boolean cut with 3D fillet.")),
            ("CAD_FEATURE_STRATEGIES", _bullet("cfs-00005", "Unrelated gear tooth involute profile formula.")),
            ("CAD_FAILURE_PATTERNS", _bullet("cfp-00006", "No-code payload signature: ProgramPolicy syntax_error.")),
        )
        meta = {
            "cfs-00001": {"status": "stable", "applicability": {"operations": ["hole"]}},
            "cfs-00002": {"status": "stable", "applicability": {"operations": ["cut"]}},
            "cfs-00003": {"status": "candidate", "applicability": {"operations": ["revolve"]}},
            "cfs-00004": {"status": "candidate", "applicability": {"operations": ["fillet", "pocket"]}},
            "cfs-00005": {"status": "candidate", "applicability": {"geometry": ["gear"]}},
        }
        retriever = PlaybookRetriever(top_k=3, always_on_k=1, use_applicability=True, filter_noise=True)
        selected, report = retriever.select(pb, question="做一个带圆角和凹槽的板，再打通孔", meta=meta)
        self.assertEqual(report["selected_count"], 3)
        self.assertEqual(report["dropped_noise_count"], 1)
        self.assertIn("cfs-00001", report["always_on_ids"])
        self.assertIn("cfs-00004", selected)
        self.assertNotIn("cfp-00006", selected)

        # Chinese revolve query should pull cfs-00003
        signals = extract_task_signals("旋转体回转轴零件")
        self.assertIn("revolve", signals["operations"])
        selected_rev, _ = retriever.select(pb, question="旋转体回转轴零件", meta=meta)
        self.assertIn("cfs-00003", selected_rev)

    def test_retriever_cuts_seed_playbook_size(self):
        seed_path = REPO_ROOT / "app" / "seed" / "playbook.txt"
        seed_text = seed_path.read_text(encoding="utf-8")
        retriever = PlaybookRetriever(top_k=12, always_on_k=4, filter_noise=True)
        selected, report = retriever.select(
            seed_text, question="A flat rectangular plate with 4 through holes and filleted corners."
        )
        self.assertLessEqual(report["selected_count"], 12)
        self.assertLess(len(selected), len(seed_text) * 0.5)

    def test_cad_generator_records_retrieval_stats(self):
        retriever = PlaybookRetriever(top_k=2, always_on_k=1)
        gen = CadGenerator(None, "deepseek", "fake", 128, retriever=retriever)
        pb = _playbook(
            ("CAD_FEATURE_STRATEGIES", _bullet("cfs-00001", "Rule one about holes.", helpful=5)),
            ("CAD_FEATURE_STRATEGIES", _bullet("cfs-00002", "Rule two about fillets.", helpful=1)),
            ("CAD_FEATURE_STRATEGIES", _bullet("cfs-00003", "Rule three about gears.", helpful=0)),
        )
        with mock.patch.object(
            Generator, "generate", return_value=("{}", [], {"prompt_num_tokens": 10})
        ) as mocked:
            gen.generate("make a plate with holes", pb, call_id="c1")
            passed_pb = mocked.call_args.kwargs["playbook"]
        self.assertLessEqual(len(parse_entries(passed_pb)), 2)
        self.assertEqual(gen.retrieval_stats()["retrieval_calls"], 1)

    def test_clean_playbook_script(self):
        pb = _playbook(
            ("CAD_FAILURE_PATTERNS", _bullet("cfp-00001", "No final answer found sentinel string.")),
            ("CAD_FEATURE_STRATEGIES", _bullet("cfs-00002", "Keep cutters overshooting both outer faces cleanly.")),
            ("CAD_FEATURE_STRATEGIES", _bullet("cfs-00003", "Keep cutters overshooting both outer faces cleanly!")),
        )
        meta = {
            "cfp-00001": {"id": "cfp-00001"},
            "cfs-00002": {"id": "cfs-00002"},
            "cfs-00003": {"id": "cfs-00003"},
        }
        cleaned, cleaned_meta, report = clean_playbook(pb, meta, max_chars=200, max_sentences=2)
        self.assertEqual(report["removed_noise_count"], 1)
        self.assertEqual(report["deduped_count"], 1)
        # _playbook inserts at section top, so cfs-00003 appears first and is retained
        self.assertEqual(list(cleaned_meta.keys()), ["cfs-00003"])
        self.assertIn("cfs-00003", cleaned)
        self.assertNotIn("cfs-00002", cleaned)
        self.assertNotIn("cfp-00001", cleaned)


class TestRendererSpatialAuditAndVisualCritic(unittest.TestCase):
    def test_renderer_and_spatial_audit_on_real_cadquery(self):
        import cadquery as cq

        from cadkit.geometry_inspector import inspect as cq_inspect
        from cadkit.renderer import render_multiview_png
        from cadkit.spatial_audit import audit_geometry_against_task

        workdir = _make_workdir()
        try:
            # 1. Plain box without requested holes/fillets
            plain_box = cq.Workplane("XY").box(40, 20, 8)
            plain_rep = cq_inspect(plain_box)
            audit_fail = audit_geometry_against_task(
                plain_rep, "做一个带通孔和圆角的矩形板"
            )
            codes = {i["code"] for i in audit_fail["major_issues"]}
            self.assertIn("missing_holes", codes)
            self.assertIn("missing_fillets", codes)

            # 2. Box with actual hole + vertical fillets
            good_part = (
                cq.Workplane("XY")
                .box(40, 20, 8)
                .edges("|Z")
                .fillet(2)
                .faces(">Z")
                .workplane()
                .hole(6)
            )
            good_rep = cq_inspect(good_part)
            step_path = workdir / "good.step"
            cq.exporters.export(good_part, str(step_path))
            self.assertTrue(step_path.exists())

            audit_ok = audit_geometry_against_task(
                good_rep, "做一个带通孔和圆角的矩形板", step_path=step_path
            )
            self.assertTrue(audit_ok["passed"], msg=audit_ok["major_issues"])

            # 3. Render 6-view PNG
            png_path = workdir / "preview_views.png"
            render_res = render_multiview_png(step_path, png_path, title="Test Plate")
            self.assertTrue(render_res["success"], msg=render_res)
            self.assertTrue(png_path.exists())
            self.assertGreater(png_path.stat().st_size, 5000)

            # 4. Empty fake mock report must not trigger false positives
            empty_audit = audit_geometry_against_task({"shape": {}, "topology": {}}, "plate with holes")
            self.assertTrue(empty_audit["passed"])
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

    def test_visual_critic_unavailable_and_mocked(self):
        workdir = _make_workdir()
        try:
            critic_off = VisualCritic()
            res_off = critic_off.review("box", workdir / "missing.png")
            self.assertEqual(res_off["visual_verdict"], "unavailable")
            self.assertFalse(res_off["available"])

            img = workdir / "dummy.png"
            img.write_bytes(b"\x89PNG\r\n\x1a\nfake")

            fake_resp = SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(
                            content=json.dumps(
                                {
                                    "visual_verdict": "needs_revision",
                                    "issues": [
                                        {
                                            "severity": "major",
                                            "view": "Top (XY)",
                                            "description": "Missing corner holes",
                                            "fix_suggestion": "Cut 4 through holes",
                                        }
                                    ],
                                    "summary": "Missing holes visible from top view.",
                                }
                            )
                        )
                    )
                ]
            )
            fake_client = mock.MagicMock()
            fake_client.chat.completions.create.return_value = fake_resp
            critic = VisualCritic(client=fake_client, model="gpt-4o-mini")
            res = critic.review("plate with 4 holes", img, "faces=6")
            self.assertEqual(res["visual_verdict"], "needs_revision")
            self.assertEqual(len(res["issues"]), 1)
        finally:
            shutil.rmtree(workdir, ignore_errors=True)


class TestPipelineClosedLoop(unittest.TestCase):
    def test_harness_noise_skips_curator_and_preserves_playbook(self):
        from app import pipeline

        workdir = _make_workdir()
        try:
            state_dir = workdir / "state"
            paths = pipeline.ensure_state(state_dir)
            pb_before = paths["playbook"].read_text(encoding="utf-8")
            curate_calls = []

            class _FakeProc:
                def __init__(self, *args, **kwargs):
                    self.workdir = workdir / "run"

                def process_task_data(self, tasks):
                    return [{"question": "q", "context": "{}", "target": "t"}]

                def answer_is_correct(self, program, target):
                    return False

                def evidence_for(self, program, target):
                    return {
                        "status": "syntax_error",
                        "failure_type": "syntax_error",
                        "report": {"shape": {}, "topology": {}},
                        "constraints": {"passed": False, "checks": [], "failed_checks": []},
                        "workdir": str(self.workdir),
                        "step_path": None,
                    }

            class _FakeGen:
                def __init__(self, *args, **kwargs):
                    pass

                def generate(self, **kwargs):
                    return "", [], {"prompt_num_tokens": 5, "response_num_tokens": 0}

            class _FakeCur:
                def __init__(self, *args, **kwargs):
                    pass

                def curate(self, **kwargs):
                    curate_calls.append(1)
                    return kwargs["current_playbook"], 1, [], {}

                def quality_report(self, pb):
                    return {"entries_total": 1, "rejected_noise": 0, "compacted": 0}

            with (
                mock.patch.object(pipeline.utils, "initialize_clients", return_value=(None, None, None)),
                mock.patch.object(pipeline, "DataProcessor", _FakeProc),
                mock.patch.object(pipeline, "Generator", _FakeGen),
                mock.patch.object(pipeline, "CadCurator", _FakeCur),
            ):
                rec = pipeline.generate_and_adapt(
                    "make a plate", adapt=True, state_dir=state_dir, max_attempts=1, render_views=False
                )

            self.assertEqual(curate_calls, [])
            self.assertEqual(paths["playbook"].read_text(encoding="utf-8"), pb_before)
            self.assertIsNotNone(rec["attempts"][0]["skipped_curation_reason"])
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

    def test_spatial_audit_triggers_repair_round(self):
        from app import pipeline

        workdir = _make_workdir()
        try:
            state_dir = workdir / "state"
            reflections_seen = []

            class _FakeProc:
                def __init__(self, *args, **kwargs):
                    self.workdir = workdir / "run"

                def process_task_data(self, tasks):
                    return [{"question": "plate with holes", "context": "{}", "target": "t"}]

                def answer_is_correct(self, program, target):
                    return True

                def evidence_for(self, program, target):
                    if program == "NO_HOLES":
                        rep = {
                            "shape": {"is_valid": True, "solid_count": 1, "bbox_size": [40, 20, 8], "volume": 6400},
                            "topology": {"faces": 6, "faces_by_surface_type": {"GeomAbs_Plane": 6}, "cylinders": []},
                        }
                    else:
                        rep = {
                            "shape": {"is_valid": True, "solid_count": 1, "bbox_size": [40, 20, 8], "volume": 6000},
                            "topology": {
                                "faces": 7,
                                "faces_by_surface_type": {"GeomAbs_Plane": 6, "GeomAbs_Cylinder": 1},
                                "cylinders": [{"radius": 3.0, "convexity": "concave"}],
                            },
                        }
                    return {
                        "status": "success",
                        "failure_type": None,
                        "report": rep,
                        "constraints": {"passed": True, "checks": [], "failed_checks": []},
                        "workdir": str(self.workdir),
                        "step_path": None,
                    }

            class _FakeGen:
                calls = 0

                def __init__(self, *args, **kwargs):
                    pass

                def generate(self, **kwargs):
                    _FakeGen.calls += 1
                    reflections_seen.append(kwargs.get("reflection"))
                    prog = "NO_HOLES" if _FakeGen.calls == 1 else "WITH_HOLES"
                    return json.dumps({"reasoning": "r", "final_answer": prog}), [], {}

            with (
                mock.patch.object(pipeline.utils, "initialize_clients", return_value=(None, None, None)),
                mock.patch.object(pipeline, "DataProcessor", _FakeProc),
                mock.patch.object(pipeline, "Generator", _FakeGen),
            ):
                rec = pipeline.generate_and_adapt(
                    "make a plate with holes",
                    adapt=False,
                    state_dir=state_dir,
                    max_attempts=3,
                    render_views=False,
                )

            self.assertEqual(rec["attempts_used"], 2)
            self.assertTrue(rec["is_correct"])
            self.assertIn("missing_holes", reflections_seen[1])
            self.assertIn("NO_HOLES", reflections_seen[1])
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

    def test_visual_critic_triggers_repair_round(self):
        from app import pipeline

        workdir = _make_workdir()
        try:
            state_dir = workdir / "state"
            step_file = workdir / "model.step"
            step_file.write_text("dummy", encoding="utf-8")
            png_file = workdir / "run" / "preview_views.png"
            png_file.parent.mkdir(parents=True, exist_ok=True)
            png_file.write_bytes(b"\x89PNG\r\n\x1a\nfake")

            class _FakeProc:
                def __init__(self, *args, **kwargs):
                    self.workdir = workdir / "run"

                def process_task_data(self, tasks):
                    return [{"question": "simple block", "context": "{}", "target": "t"}]

                def answer_is_correct(self, program, target):
                    return True

                def evidence_for(self, program, target):
                    return {
                        "status": "success",
                        "failure_type": None,
                        "report": {
                            "shape": {"is_valid": True, "solid_count": 1, "bbox_size": [10, 10, 10], "volume": 1000},
                            "topology": {"faces": 6, "faces_by_surface_type": {"GeomAbs_Plane": 6}},
                        },
                        "constraints": {"passed": True, "checks": [], "failed_checks": []},
                        "workdir": str(self.workdir),
                        "step_path": str(step_file),
                    }

            class _FakeGen:
                calls = 0

                def __init__(self, *args, **kwargs):
                    pass

                def generate(self, **kwargs):
                    _FakeGen.calls += 1
                    return json.dumps({"reasoning": "r", "final_answer": f"P{_FakeGen.calls}"}), [], {}

            verdicts = [
                {
                    "available": True,
                    "visual_verdict": "needs_revision",
                    "issues": [
                        {
                            "severity": "major",
                            "view": "Front (XZ)",
                            "description": "Wrong height ratio",
                            "fix_suggestion": "Double Z height",
                        }
                    ],
                    "summary": "Fix height.",
                },
                {"available": True, "visual_verdict": "pass", "issues": [], "summary": "Looks good."},
            ]

            with (
                mock.patch.object(pipeline.utils, "initialize_clients", return_value=(None, None, None)),
                mock.patch.object(pipeline, "DataProcessor", _FakeProc),
                mock.patch.object(pipeline, "Generator", _FakeGen),
                mock.patch.object(pipeline, "export_stl", return_value=False),
                mock.patch.object(pipeline, "render_multiview_png", return_value={"success": True}),
                mock.patch.object(pipeline.VisualCritic, "review", side_effect=verdicts),
            ):
                rec = pipeline.generate_and_adapt(
                    "simple block",
                    adapt=False,
                    state_dir=state_dir,
                    max_attempts=3,
                    render_views=True,
                    visual_review=True,
                )

            self.assertEqual(rec["attempts_used"], 2)
            self.assertTrue(rec["is_correct"])
            self.assertEqual(rec["attempts"][0]["visual_verdict"], "needs_revision")
            self.assertEqual(rec["attempts"][1]["visual_verdict"], "pass")
        finally:
            shutil.rmtree(workdir, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
