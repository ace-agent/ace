"""ACE4CAD application pipeline (Web UI backend).

Isolation contract
------------------
The application keeps **its own** state under ``app/state/``:

* ``playbook.txt`` + ``playbook_meta.jsonl`` + ``playbook_audit.jsonl``
  - a copy of an adapted playbook used by the experiments (seed);
* ``runs/`` - one directory per request (CadQuery program, STEP, STL, reports);
* ``runs_index.jsonl`` - history.

Nothing in ``results/`` (experiment outputs) is ever written, so interactive
use *cannot* change the numbers reported by the experiments. Conversely, the
experiments never read ``app/state/``.

This is the "offline adaptation -> online adaptation" split of ACE:

* offline: run the experiment / adaptation pipeline, obtain a good playbook;
* online: each app request is one ACE step - generate, execute, reflect with
  the geometry evidence brief, tag bullets, curate (dedup/promote/retire/prune)
  and persist the updated playbook.
"""

from __future__ import annotations

import json
import re
import shutil
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

import cadquery as cq  # noqa: E402

import playbook_utils  # noqa: E402
import utils  # noqa: E402  # loads .env, provides initialize_clients/extract_answer
from ace.core.generator import Generator  # noqa: E402
from cadkit.evidence import build_reflection_brief  # noqa: E402
from cadkit.task_schema import CadTask  # noqa: E402
from eval.cad.curator import CadCurator  # noqa: E402
from eval.cad.data_processor import DataProcessor  # noqa: E402
from eval.cad.playbook import (  # noqa: E402
    CAD_SECTIONS,
    PlaybookStore,
    initial_playbook_text,
    parse_entries,
)
from eval.cad.prompts.cad_curator import (  # noqa: E402
    CAD_CURATOR_PROMPT,
    CAD_CURATOR_PROMPT_NO_GT,
)
from eval.cad.prompts.cad_generator import CAD_GENERATOR_PROMPT  # noqa: E402
from eval.cad.prompts.cad_reflector import (  # noqa: E402
    CAD_REFLECTOR_PROMPT,
    CAD_REFLECTOR_PROMPT_NO_GT,
)
from eval.cad.reflection import CadReflector  # noqa: E402

STATE_DIR = ROOT / "app" / "state"
PROFILE_DIR = ROOT / "configs" / "llm"
DEFAULT_PROFILE = "deepseek_flash_high.json"
LONG_PROFILE = "deepseek_flash_high_32k.json"
DEFAULT_TOKEN_BUDGET = 4000

ProgressFn = Callable[[str, str], None]


# ---------------------------------------------------------------------------
# state helpers
# ---------------------------------------------------------------------------
def state_paths(state_dir: Path = STATE_DIR) -> Dict[str, Path]:
    state_dir = Path(state_dir)
    return {
        "dir": state_dir,
        "playbook": state_dir / "playbook.txt",
        "meta": state_dir / "playbook_meta.jsonl",
        "audit": state_dir / "playbook_audit.jsonl",
        "runs": state_dir / "runs",
        "index": state_dir / "runs_index.jsonl",
    }


def find_seed_playbook() -> Optional[Path]:
    """Canonical seed: the committed snapshot, then the clean B4 rerun.

    The committed snapshot (app/seed/playbook.txt) is the app's default: after
    the FutureCAD-50 warm-start experiment it holds the r1 final playbook.
    ``results/`` is gitignored and absent in a fresh clone, so it must not take
    precedence over the versioned seed (otherwise ``--reseed`` in a dev
    checkout would silently revert to an older clean20 playbook).
    """
    snapshot = ROOT / "app" / "seed" / "playbook.txt"
    if snapshot.exists():
        return snapshot
    candidates = sorted(ROOT.glob("results/experiment_clean20/B4/r*/adapt/**/final_playbook.txt"))
    return candidates[-1] if candidates else None


def ensure_state(state_dir: Path = STATE_DIR, reseed: bool = False) -> Dict[str, Path]:
    paths = state_paths(state_dir)
    paths["dir"].mkdir(parents=True, exist_ok=True)
    paths["runs"].mkdir(parents=True, exist_ok=True)

    if reseed or not paths["playbook"].exists():
        seed = find_seed_playbook()
        if seed is not None:
            text = seed.read_text(encoding="utf-8", errors="replace")
            paths["playbook"].write_text(text, encoding="utf-8")
            # copy sidecar + audit from the same adaptation directory if present
            adapt_dir = seed.parent if seed.name == "playbook.txt" else seed.parents[1]
            for name, key in (("playbook_meta.jsonl", "meta"), ("playbook_audit.jsonl", "audit")):
                source = adapt_dir / name
                if source.exists():
                    shutil.copy2(source, paths[key])
        else:
            paths["playbook"].write_text(initial_playbook_text(), encoding="utf-8")
    return paths


def read_playbook(paths: Dict[str, Path]) -> str:
    return paths["playbook"].read_text(encoding="utf-8", errors="replace")


def write_playbook(paths: Dict[str, Path], text: str) -> None:
    paths["playbook"].write_text(text, encoding="utf-8")


def load_profile(kind: str = "default") -> Dict[str, Any]:
    name = LONG_PROFILE if kind == "long" else DEFAULT_PROFILE
    path = PROFILE_DIR / name
    return json.loads(path.read_text(encoding="utf-8-sig"))


# ---------------------------------------------------------------------------
# response parsing
# ---------------------------------------------------------------------------
def parse_generation(response: str) -> Dict[str, Any]:
    """Extract the CadQuery program (``final_answer``) and metadata from a reply."""
    result: Dict[str, Any] = {"program": "", "reasoning": "", "plan": [], "bullet_ids": []}
    if not response:
        return result

    text = response.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z0-9]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text)

    try:
        obj = json.loads(text)
    except ValueError:
        obj = None

    if isinstance(obj, dict):
        program = obj.get("final_answer")
        if isinstance(program, (dict, list)):
            program = json.dumps(program, ensure_ascii=False)
        result["program"] = str(program or "")
        result["reasoning"] = str(obj.get("reasoning") or "")
        plan = obj.get("plan")
        result["plan"] = plan if isinstance(plan, list) else []
        bullet_ids = obj.get("bullet_ids")
        result["bullet_ids"] = bullet_ids if isinstance(bullet_ids, list) else []
        return result

    # Fallback: decode the final_answer string with the JSON scanner.
    decoder = json.JSONDecoder()
    match = re.search(r'"final_answer"\s*:\s*"', response)
    if match:
        try:
            value, _ = decoder.raw_decode(response[match.end() - 1:])
            result["program"] = str(value)
        except ValueError:
            pass
    if not result["program"]:
        result["program"] = utils.extract_answer(response)
    return result


def _next_global_id(playbook_text: str) -> int:
    """Next numeric id for new bullets (``<slug>-00001``)."""
    highest = 0
    for entry in parse_entries(playbook_text):
        match = re.search(r"-(\d+)$", str(entry.get("id", "")))
        if match:
            highest = max(highest, int(match.group(1)))
    return highest + 1


def _playbook_stats(text: str) -> Dict[str, Any]:
    try:
        return playbook_utils.get_playbook_stats(text)
    except Exception:  # noqa: BLE001 - stats are best-effort
        return {"total_bullets": len(parse_entries(text))}


# ---------------------------------------------------------------------------
# STL for the viewer
# ---------------------------------------------------------------------------
def export_stl(step_path: Path, stl_path: Path) -> bool:
    try:
        shape = cq.importers.importStep(str(step_path))
        cq.exporters.export(shape, str(stl_path), tolerance=0.1, angularTolerance=0.2)
        return stl_path.exists() and stl_path.stat().st_size > 84
    except Exception:  # noqa: BLE001 - viewer mesh is optional
        return False


# ---------------------------------------------------------------------------
# the pipeline
# ---------------------------------------------------------------------------
def _hint_for(
    status: str,
    generator_empty: bool,
    program: str,
    is_correct: bool,
    attempts_used: int,
) -> Optional[str]:
    if generator_empty:
        hint = (
            "Generator 返回了空内容（response 长度为 0，通常是把该档位的 max_tokens 全部用在了思考上）。"
            "请把「模型档位」切到「长任务（32k）」或简化描述后重试。"
        )
    elif not program:
        hint = "Generator 没有给出可执行的 CadQuery 程序（final_answer 为空）。"
    elif status == "step_roundtrip_mismatch":
        hint = (
            "程序执行成功、几何约束通过，但导出的 STEP 重新导入后未通过一致性检查"
            "（BRep 有效性或往返误差）。详见“几何检查”页。"
        )
    elif status == "kernel_operation_failed":
        hint = (
            "几何内核操作失败（例如 sweep / fillet / union 无法完成，通常是路径点顺序、"
            "切线不连续或参数不合理）。详见“几何检查”页的异常信息。"
        )
    elif status == "null_shape":
        hint = "程序没有产出任何几何实体。"
    elif status == "step_export_failure":
        hint = "几何构建成功但 STEP 导出失败。"
    elif status in ("syntax_error", "forbidden_api", "runtime_error"):
        hint = "程序在沙箱中执行失败，详见“几何检查”页的异常信息。"
    elif status != "success":
        hint = "程序执行未成功，详见“几何检查”页的状态与异常信息。"
    elif not is_correct:
        hint = "程序运行成功，但几何检查未通过（约束不满足），详见“几何检查”页。"
    else:
        hint = None
    if attempts_used > 1 and not is_correct and hint is not None:
        hint = f"已尝试 {attempts_used} 次仍未通过。" + hint
    return hint


def generate_and_adapt(
    instruction: str,
    *,
    adapt: bool = True,
    profile: str = "default",
    state_dir: Path = STATE_DIR,
    progress: Optional[ProgressFn] = None,
    timeout_s: float = 120.0,
    max_attempts: int = 3,
) -> Dict[str, Any]:
    """Run one ACE4CAD step for a free-form instruction.

    Up to ``max_attempts`` attempts are made. After every failed attempt (and
    after a successful one, when ``adapt`` is on) the geometry evidence is
    reflected on and curated into the playbook before the next attempt; the
    next Generator call receives the reflection and the updated playbook.

    Returns a JSON-serialisable dict with the program, geometry summary,
    playbook update and file locations.
    """
    instruction = (instruction or "").strip()
    if not instruction:
        raise ValueError("instruction is empty")
    max_attempts = max(1, min(int(max_attempts or 1), 8))

    def report(stage: str, message: str = "") -> None:
        if progress is not None:
            progress(stage, message)

    paths = ensure_state(state_dir)
    run_id = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
    llm_dir = paths["dir"] / "llm_logs" / run_id
    llm_dir.mkdir(parents=True, exist_ok=True)
    started = time.time()

    settings = load_profile(profile)
    provider = settings["api_provider"]
    temperature = float(settings.get("temperature", 0.0))
    extra_body = settings.get("extra_body")
    max_tokens = int(settings.get("max_tokens", 8192))
    gen_model = settings["generator_model"]
    ref_model = settings.get("reflector_model", gen_model)
    cur_model = settings.get("curator_model", gen_model)

    gen_client, ref_client, cur_client = utils.initialize_clients(provider)

    task = CadTask(
        task_id=f"app-{run_id}",
        instruction=instruction,
        units="mm",
        coordinate_system={
            "origin": "part_centre",
            "axes": {"x": "length", "y": "width", "z": "height"},
        },
        constraints={"expected_solid_count": 1},
        tolerances={},
        output_format="step",
        metadata={
            "source": "webui",
            "app_run_id": run_id,
            "difficulty": "interactive",
            "license": "user-provided",
        },
    )

    processor = DataProcessor(
        task_name="app",
        run_root=str(paths["runs"]),
        timeout_s=timeout_s,
        verify_roundtrip=True,
        feedback_mode="evidence",
        grading_mode="constraints",
    )
    sample = processor.process_task_data([task])[0]
    question, context, target = sample["question"], sample["context"], sample["target"]

    playbook_text = read_playbook(paths)

    generator = Generator(
        gen_client, provider, gen_model, max_tokens,
        prompt_template=CAD_GENERATOR_PROMPT,
        temperature=temperature, extra_body=extra_body,
    )
    reflector = (
        CadReflector(
            ref_client, provider, ref_model, max_tokens,
            prompt_template=CAD_REFLECTOR_PROMPT,
            prompt_template_no_gt=CAD_REFLECTOR_PROMPT_NO_GT,
            temperature=temperature, extra_body=extra_body,
        )
        if adapt
        else None
    )
    store = PlaybookStore(meta_path=paths["meta"], audit_path=paths["audit"]) if adapt else None
    curator = (
        CadCurator(
            cur_client, provider, cur_model, max_tokens,
            store=store,
            prompt_template=CAD_CURATOR_PROMPT,
            prompt_template_no_gt=CAD_CURATOR_PROMPT_NO_GT,
            temperature=temperature, extra_body=extra_body,
        )
        if adapt
        else None
    )

    usage = {"prompt": 0, "completion": 0}

    def add_usage(call_info: Any) -> None:
        if isinstance(call_info, dict):
            usage["prompt"] += int(call_info.get("prompt_num_tokens") or 0)
            usage["completion"] += int(call_info.get("response_num_tokens") or 0)

    operations_all: List[Dict[str, Any]] = []
    attempts_log: List[Dict[str, Any]] = []
    reflection_text = ""
    reflection_for_gen = "(empty)"
    last: Dict[str, Any] = {}

    for attempt in range(1, max_attempts + 1):
        prefix = f"第 {attempt}/{max_attempts} 次尝试：" if max_attempts > 1 else ""
        attempt_started = time.time()

        report("generating", f"{prefix}Generator 正在编写 CadQuery 程序…")
        response, _bullet_ids, call_info = generator.generate(
            question=question,
            playbook=playbook_text,
            context=context,
            reflection=reflection_for_gen,
            use_json_mode=False,
            call_id=f"{run_id}_gen_a{attempt}",
            log_dir=str(llm_dir),
        )
        add_usage(call_info)
        generator_empty = not (response or "").strip()
        parsed = parse_generation(response)
        program = parsed["program"]

        report("executing", f"{prefix}正在沙箱中执行 CadQuery 程序并检查几何…")
        is_correct = processor.answer_is_correct(program, target)
        execution = processor.evidence_for(program, target) or {}
        report_obj = execution.get("report") or {}
        workdir = Path(execution.get("workdir") or (paths["runs"] / task.task_id))
        workdir.mkdir(parents=True, exist_ok=True)
        shape_report = report_obj.get("shape") or {}
        topology = report_obj.get("topology") or {}
        step_path = Path(execution["step_path"]) if execution.get("step_path") else None

        stl_path: Optional[Path] = None
        if step_path and step_path.exists():
            report("meshing", f"{prefix}正在为 3D 预览生成网格…")
            candidate = workdir / "model.stl"
            if export_stl(step_path, candidate):
                stl_path = candidate

        status_attempt = "success" if execution.get("status") == "success" else str(execution.get("status") or "error")

        # ---- reflection + curation after this attempt (online adaptation) ----
        if adapt:
            report("reflecting", f"{prefix}Reflector 正在基于几何证据反思…")
            brief = build_reflection_brief(report_obj, task=task)
            brief["verdict"] = "correct" if is_correct else "incorrect"
            refs = brief.setdefault("evidence_refs", [])
            if "verdict" not in refs:
                refs.append("verdict")
            environment_feedback = json.dumps(brief, ensure_ascii=False, indent=2)
            used_bullets = playbook_utils.extract_playbook_bullets(
                playbook_text, parsed.get("bullet_ids") or []
            )
            reflection_text, bullet_tags, reflect_call = reflector.reflect(
                question=question,
                reasoning_trace=response,
                predicted_answer=program,
                ground_truth=None,
                environment_feedback=environment_feedback,
                bullets_used=used_bullets,
                use_ground_truth=False,
                use_json_mode=False,
                call_id=f"{run_id}_reflect_a{attempt}",
                log_dir=str(llm_dir),
            )
            add_usage(reflect_call)
            if bullet_tags:
                playbook_text = playbook_utils.update_bullet_counts(playbook_text, bullet_tags)

            report("curating", f"{prefix}Curator 正在整理 Playbook（去重 / 晋升 / 淘汰 / 剪枝）…")
            stats = _playbook_stats(playbook_text)
            new_playbook, _next_id, operations, cur_call = curator.curate(
                current_playbook=playbook_text,
                recent_reflection=reflection_text,
                question_context=context,
                current_step=attempt,
                total_samples=max_attempts,
                token_budget=DEFAULT_TOKEN_BUDGET,
                playbook_stats=stats,
                use_ground_truth=False,
                use_json_mode=False,
                call_id=f"{run_id}_curate_a{attempt}",
                log_dir=str(llm_dir),
                next_global_id=_next_global_id(playbook_text),
            )
            add_usage(cur_call)
            playbook_text = new_playbook
            write_playbook(paths, playbook_text)
            for op in operations:
                item = {
                    "attempt": attempt,
                    "id": op.get("id"),
                    "type": op.get("type"),
                    "section": op.get("section"),
                    "content": str(op.get("content") or "")[:400],
                }
                operations_all.append(item)
            reflection_for_gen = reflection_text
        else:
            if not is_correct:
                feedback = execution.get("constraints") or {}
                reflection_for_gen = (
                    "Previous attempt failed. "
                    f"status={status_attempt}; failure_type={execution.get('failure_type')}; "
                    f"failed_checks={feedback.get('failed_checks')}; "
                    f"exception={execution.get('exception')}. "
                    "Fix the problem and return a new program."
                )
            else:
                reflection_for_gen = "(empty)"

        attempts_log.append(
            {
                "attempt": attempt,
                "status": status_attempt,
                "failure_type": execution.get("failure_type"),
                "is_correct": bool(is_correct),
                "generator_empty": bool(generator_empty),
                "failed_checks": (execution.get("constraints") or {}).get("failed_checks"),
                "workdir": str(workdir),
                "duration_s": round(time.time() - attempt_started, 1),
            }
        )

        last = {
            "status": status_attempt,
            "program": program,
            "parsed": parsed,
            "response": response,
            "is_correct": bool(is_correct),
            "generator_empty": bool(generator_empty),
            "execution": execution,
            "report_obj": report_obj,
            "shape_report": shape_report,
            "topology": topology,
            "step_path": step_path,
            "stl_path": stl_path,
            "workdir": workdir,
        }

        if is_correct:
            break
        # failed: the loop continues with reflection_for_gen for the next attempt

    status = last.get("status", "error")
    execution = last.get("execution") or {}
    shape_report = last.get("shape_report") or {}
    topology = last.get("topology") or {}
    workdir = last.get("workdir") or (paths["runs"] / task.task_id)
    step_path = last.get("step_path")
    stl_path = last.get("stl_path")
    program = last.get("program") or ""
    parsed = last.get("parsed") or {"reasoning": "", "plan": []}
    is_correct = bool(last.get("is_correct"))
    generator_empty = bool(last.get("generator_empty"))
    report_obj = last.get("report_obj") or {}

    roundtrip_info = execution.get("roundtrip") or {}
    roundtrip_differences = roundtrip_info.get("differences") if isinstance(roundtrip_info, dict) else None
    hint = _hint_for(status, generator_empty, program, is_correct, len(attempts_log))

    entries_total = len(parse_entries(playbook_text))
    non_parametric_rate = None
    if adapt and curator is not None:
        quality: Dict[str, Any] = {}
        try:
            quality = curator.quality_report(playbook_text)
        except Exception:  # noqa: BLE001
            quality = {}
        entries_total = int(quality.get("entries_total") or entries_total)
        non_parametric_rate = quality.get("non_parametric_rate")
        playbook_update: Dict[str, Any] = {
            "enabled": True,
            "operations": operations_all,
            "entries_total": entries_total,
            "non_parametric_rate": non_parametric_rate,
            "reflection": reflection_text[:4000],
        }
    else:
        playbook_update = {"enabled": False}

    record = {
        "run_id": run_id,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "instruction": instruction,
        "status": status,
        "failure_type": execution.get("failure_type"),
        "is_correct": is_correct,
        "generator_empty": generator_empty,
        "hint": hint,
        "roundtrip_differences": roundtrip_differences,
        "max_attempts": max_attempts,
        "attempts_used": len(attempts_log),
        "attempts": attempts_log,
        "program": program,
        "reasoning": parsed.get("reasoning", ""),
        "plan": parsed.get("plan", []),
        "workdir": str(workdir),
        "llm_log_dir": str(llm_dir),
        "step_available": bool(step_path and step_path.exists()),
        "stl_url": f"/api/runs/{run_id}/model.stl" if stl_path else None,
        "step_url": f"/api/runs/{run_id}/model.step" if step_path and step_path.exists() else None,
        "code_url": f"/api/runs/{run_id}/program.py",
        "geometry": {
            "is_valid": shape_report.get("is_valid"),
            "is_null": shape_report.get("is_null"),
            "solid_count": shape_report.get("solid_count"),
            "bbox_size": shape_report.get("bbox_size"),
            "volume": shape_report.get("volume"),
            "area": shape_report.get("area"),
            "faces": topology.get("faces"),
            "edges": topology.get("edges"),
            "cylinders": len(topology.get("cylinders") or []),
            "faces_by_surface_type": topology.get("faces_by_surface_type"),
            "roundtrip": (execution.get("roundtrip") or {}).get("passed"),
        },
        "checks": {
            "passed": (execution.get("constraints") or {}).get("passed"),
            "failed_checks": (execution.get("constraints") or {}).get("failed_checks"),
            "checks": (execution.get("constraints") or {}).get("checks"),
        },
        "exception": execution.get("exception"),
        "playbook": playbook_update,
        "prompt_tokens": int(usage["prompt"]),
        "completion_tokens": int(usage["completion"]),
        "duration_s": round(time.time() - started, 2),
    }

    # persist history (one JSON line)
    with paths["index"].open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")

    report("done", "完成")
    return record


# ---------------------------------------------------------------------------
# read helpers for the API
# ---------------------------------------------------------------------------
def load_history(state_dir: Path = STATE_DIR, limit: int = 50) -> List[Dict[str, Any]]:
    paths = state_paths(state_dir)
    if not paths["index"].exists():
        return []
    items: List[Dict[str, Any]] = []
    for line in paths["index"].read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if line:
            try:
                items.append(json.loads(line))
            except ValueError:
                continue
    return items[-limit:][::-1]


def find_run(run_id: str, state_dir: Path = STATE_DIR) -> Optional[Dict[str, Any]]:
    for record in load_history(state_dir, limit=10000):
        if record.get("run_id") == run_id:
            return record
    return None


def _within(path: Path, root: Path) -> bool:
    """True when ``path`` is inside ``root`` (resolved, strict descendant)."""
    try:
        path = path.resolve()
        root = root.resolve()
    except OSError:
        return False
    return path != root and root in path.parents


def delete_run(run_id: str, state_dir: Path = STATE_DIR) -> Dict[str, Any]:
    """Remove one history record and its files (workdir + llm logs).

    Deliberately does **not** touch the playbook / sidecar / audit files: the
    experience gained from the run is a persistent effect and stays.
    Paths outside the app state directory are never deleted.
    """
    paths = state_paths(state_dir)
    index = paths["index"]
    if not index.exists():
        raise KeyError(run_id)

    kept: List[str] = []
    target: Optional[Dict[str, Any]] = None
    for line in index.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if record.get("run_id") == run_id:
            target = record
        else:
            kept.append(line)
    if target is None:
        raise KeyError(run_id)

    removed: List[str] = []
    root = paths["dir"]
    workdir = Path(target.get("workdir") or "")
    if target.get("workdir") and _within(workdir, root) and workdir.exists():
        shutil.rmtree(workdir, ignore_errors=True)
        removed.append(str(workdir))
        parent = workdir.parent
        if parent.exists() and not any(parent.iterdir()):
            try:
                parent.rmdir()
                removed.append(str(parent))
            except OSError:
                pass

    llm_dir = Path(target.get("llm_log_dir") or (root / "llm_logs" / run_id))
    if _within(llm_dir, root) and llm_dir.exists():
        shutil.rmtree(llm_dir, ignore_errors=True)
        removed.append(str(llm_dir))

    index.write_text("\n".join(kept) + ("\n" if kept else ""), encoding="utf-8")
    return {"run_id": run_id, "deleted": True, "removed_paths": removed, "remaining": len(kept)}


def load_playbook_summary(state_dir: Path = STATE_DIR) -> Dict[str, Any]:
    paths = ensure_state(state_dir)
    text = read_playbook(paths)
    entries = parse_entries(text)
    meta: Dict[str, Dict[str, Any]] = {}
    if paths["meta"].exists():
        for line in paths["meta"].read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if line:
                try:
                    item = json.loads(line)
                    meta[str(item.get("id"))] = item
                except ValueError:
                    continue
    sections: Dict[str, int] = {}
    items: List[Dict[str, Any]] = []
    for entry in entries:
        section = entry.get("section") or "?"
        sections[section] = sections.get(section, 0) + 1
        record = meta.get(str(entry.get("id")), {})
        items.append(
            {
                "id": entry.get("id"),
                "section": section,
                "helpful": entry.get("helpful"),
                "harmful": entry.get("harmful"),
                "content": entry.get("content"),
                "status": record.get("status"),
                "applicability": record.get("applicability"),
                "evidence": record.get("evidence"),
            }
        )
    return {
        "entries_total": len(entries),
        "sections": sections,
        "seed": str(find_seed_playbook() or ""),
        "entries": items,
        "text": text,
    }
