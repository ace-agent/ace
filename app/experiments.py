"""Read-only browser for experiment artifacts under ``results/``.

The experiment cases page shows every adapt / eval case of the experiment
matrix together with:

* the task instruction and ground-truth constraints,
* the model's program, checks (expected vs actual) and rendered mesh,
* the ground-truth reference program + reference mesh (reconstructed from
  ``metadata.family`` + ``metadata.generator_params`` via scripts/generate_tasks.py),
* failure reasons,
* reflection observations/lessons and curator operations (adapt phase), or the
  playbook entries used by the generator (eval phase).

Nothing here writes into ``results/``: meshes and ground-truth artifacts are
cached under ``app/state/cache/``.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
RESULTS_DIR = ROOT / "results"
TASK_GLOBS = ("data/curated/*.jsonl", "eval/cad/data/*.jsonl")
_GT_GENERATOR: Any = None
_TASK_CACHE: Dict[str, Any] = {"key": None, "data": {}}


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def _load_json(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return default


def _is_correct(record: Dict[str, Any]) -> bool:
    return record.get("status") == "success" and record.get("constraints_passed") is True


def split_run_id(run_id: str) -> Optional[Tuple[str, str, str, str]]:
    """``experiment/group/rK/phase`` -> tuple or None when malformed."""
    parts = [p for p in str(run_id).split("/") if p]
    if len(parts) != 4:
        return None
    experiment, group, repeat, phase = parts
    if not re.fullmatch(r"r\d+", repeat) or phase not in ("adapt", "eval"):
        return None
    if any(p in (".", "..") for p in parts):
        return None
    if any(not re.fullmatch(r"[A-Za-z0-9_.\-]+", p) for p in (experiment, group)):
        return None
    return experiment, group, repeat, phase


def run_path(run_id: str) -> Path:
    parsed = split_run_id(run_id)
    if parsed is None:
        raise KeyError(run_id)
    path = (RESULTS_DIR / parsed[0] / parsed[1] / parsed[2] / parsed[3]).resolve()
    if RESULTS_DIR.resolve() not in path.parents or not path.is_dir():
        raise KeyError(run_id)
    return path


def _safe_task_id(task_id: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.\-]", "_", str(task_id))


# ---------------------------------------------------------------------------
# task registry (instruction / constraints / metadata per task_id)
# ---------------------------------------------------------------------------
def task_registry() -> Dict[str, Dict[str, Any]]:
    files: List[Path] = []
    for pattern in TASK_GLOBS:
        files.extend(sorted(ROOT.glob(pattern)))
    key = tuple((str(p), p.stat().st_mtime) for p in files if p.exists())
    cached = _TASK_CACHE
    if cached["key"] == key:
        return cached["data"]

    data: Dict[str, Dict[str, Any]] = {}
    for path in files:
        try:
            lines = path.read_text(encoding="utf-8-sig").splitlines()
        except OSError:
            continue
        for line in lines:
            line = line.strip()
            if not line:
                continue
            try:
                task = json.loads(line)
            except ValueError:
                continue
            task_id = task.get("task_id")
            if task_id and task_id not in data:
                data[task_id] = task
    cached.update({"key": key, "data": data})
    return data


# ---------------------------------------------------------------------------
# run discovery / summaries
# ---------------------------------------------------------------------------
def discover_runs() -> List[Dict[str, Any]]:
    runs: List[Dict[str, Any]] = []
    if not RESULTS_DIR.is_dir():
        return runs
    for experiment in sorted(RESULTS_DIR.iterdir()):
        if not experiment.is_dir() or experiment.name.startswith("_"):
            continue
        for group in sorted(experiment.iterdir()):
            if not group.is_dir() or group.name.startswith("_"):
                continue
            for repeat in sorted(group.iterdir()):
                if not repeat.is_dir() or not re.fullmatch(r"r\d+", repeat.name):
                    continue
                for phase in ("adapt", "eval"):
                    phase_dir = repeat / phase
                    summary = _load_json(phase_dir / "cad_execution_summary.json")
                    if not isinstance(summary, dict):
                        continue
                    executions = summary.get("executions") or []
                    if not executions:
                        continue
                    task_order: List[str] = []
                    final_index: Dict[str, int] = {}
                    for index, record in enumerate(executions):
                        task_id = record.get("task_id") or f"task-{index}"
                        if task_id not in final_index:
                            task_order.append(task_id)
                        final_index[task_id] = index
                    passed = sum(
                        1 for index in final_index.values() if _is_correct(executions[index])
                    )
                    runs.append(
                        {
                            "id": f"{experiment.name}/{group.name}/{repeat.name}/{phase}",
                            "experiment": experiment.name,
                            "group": group.name,
                            "repeat": repeat.name,
                            "phase": phase,
                            "cases": len(task_order),
                            "executions": len(executions),
                            "passed": passed,
                            "label": f"{experiment.name} · {group.name} {repeat.name} · {phase}",
                        }
                    )
    return runs


def _run_summary(run_id: str) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    path = run_path(run_id)
    summary = _load_json(path / "cad_execution_summary.json", {}) or {}
    executions = summary.get("executions") or []
    if not executions:
        raise KeyError(run_id)
    return summary, executions


def _task_entries(executions: List[Dict[str, Any]]) -> List[Tuple[str, List[int], int]]:
    """[(task_id, [execution indices], final index)] preserving first-seen order."""
    order: List[str] = []
    indices: Dict[str, List[int]] = {}
    for index, record in enumerate(executions):
        task_id = record.get("task_id") or f"task-{index}"
        if task_id not in indices:
            order.append(task_id)
            indices[task_id] = []
        indices[task_id].append(index)
    return [(task_id, indices[task_id], indices[task_id][-1]) for task_id in order]


def list_cases(run_id: str) -> Dict[str, Any]:
    """Light list of cases for one run."""
    path = run_path(run_id)
    parsed = split_run_id(run_id)
    _, executions = _run_summary(run_id)
    registry = task_registry()
    cases = []
    for task_id, indices, final_index in _task_entries(executions):
        record = executions[final_index]
        task = registry.get(task_id) or {}
        cases.append(
            {
                "task_id": task_id,
                "family": (task.get("metadata") or {}).get("family"),
                "instruction": task.get("instruction") or "",
                "status": record.get("status"),
                "is_correct": _is_correct(record),
                "failure_type": record.get("failure_type"),
                "failed_checks": record.get("failed_checks") or [],
                "executions": len(indices),
            }
        )
    return {
        "run": {
            "id": run_id,
            "experiment": parsed[0],
            "group": parsed[1],
            "repeat": parsed[2],
            "phase": parsed[3],
            "cases": len(cases),
            "executions": len(executions),
            "passed": sum(1 for c in cases if c["is_correct"]),
        },
        "cases": cases,
    }


# ---------------------------------------------------------------------------
# ground-truth reconstruction (reference program + reference mesh)
# ---------------------------------------------------------------------------
def _generator_module() -> Any:
    global _GT_GENERATOR
    if _GT_GENERATOR is None:
        spec = importlib.util.spec_from_file_location(
            "ace4cad_generate_tasks", ROOT / "scripts" / "generate_tasks.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _GT_GENERATOR = module
    return _GT_GENERATOR


def _gt_dir(task_id: str, state_dir: Path) -> Path:
    return state_dir / "cache" / "gt" / _safe_task_id(task_id)


def ensure_gt(task: Dict[str, Any], state_dir: Path) -> Dict[str, Any]:
    """Rebuild the reference program + STEP + STL for a task.

    Two sources are supported: generated tasks (``metadata.family`` +
    ``generator_params`` -> reference program via generate_tasks.py) and
    imported reference tasks (private ``metadata._reference_program`` stored by
    scripts/import_futurecad.py).  Everything is cached under
    ``app/state/cache/gt/<task_id>/``.
    """
    task_id = str(task.get("task_id") or "")
    metadata = task.get("metadata") or {}
    family = metadata.get("family")
    params = metadata.get("generator_params")
    reference_program = metadata.get("_reference_program")
    program_source: Optional[str] = None
    if isinstance(reference_program, str) and reference_program.strip():
        program_source = reference_program
    elif task_id and family and isinstance(params, dict):
        try:
            generator = _generator_module()
            if family not in generator.FAMILIES:
                return {"available": False, "reason": f"未知族 {family!r}，无法重建参考程序"}
            program_source = generator.build_program(family, params)
        except Exception as exc:  # noqa: BLE001
            return {"available": False, "reason": f"无法加载 generate_tasks.py: {exc}"}
    else:
        return {
            "available": False,
            "reason": "该任务没有 family + generator_params，也没有保存 _reference_program，无法重建参考程序（GT 约束仍然可用）",
        }

    directory = _gt_dir(task_id, state_dir)
    directory.mkdir(parents=True, exist_ok=True)
    program_path = directory / "program.py"
    meta_path = directory / "gt_meta.json"
    step_path = directory / "model.step"
    stl_path = directory / "model.stl"

    if not (program_path.exists() and step_path.exists() and meta_path.exists()):
        try:
            program = program_source
            from cadkit.executor import execute_program
            from cadkit.task_schema import CadTask

            task_obj = CadTask(
                task_id=task_id,
                instruction=str(task.get("instruction") or ""),
                units=task.get("units", "mm"),
                coordinate_system=task.get("coordinate_system") or {},
                constraints=task.get("constraints") or {},
                tolerances=task.get("tolerances") or {},
                output_format=task.get("output_format", "step"),
                metadata={},
            )
            result = execute_program(program, task=task_obj, workdir=directory,
                                     timeout_s=120.0, verify_roundtrip=True)
            meta = {
                "status": result.get("status"),
                "failure_type": result.get("failure_type"),
                "constraints_passed": (result.get("constraints") or {}).get("passed"),
                "constraints_checked": True,
            }
            meta_path.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
        except Exception as exc:  # noqa: BLE001
            return {"available": False, "reason": f"重建 GT 失败: {exc}"}

    if not stl_path.exists() and step_path.exists():
        from app.pipeline import export_stl

        export_stl(step_path, stl_path)

    meta = _load_json(meta_path, {}) or {}
    report = _load_json(directory / "geometry_report.json", {}) or {}
    shape = report.get("shape") or {}
    return {
        "available": True,
        "program": program_path.read_text(encoding="utf-8", errors="replace"),
        "code_url": f"/api/experiments/gt?task_id={task_id}&name=program.py",
        "stl_url": (
            f"/api/experiments/gt?task_id={task_id}&name=model.stl"
            if stl_path.exists()
            else None
        ),
        "step_url": (
            f"/api/experiments/gt?task_id={task_id}&name=model.step"
            if step_path.exists()
            else None
        ),
        "status": meta.get("status"),
        "constraints_passed": meta.get("constraints_passed"),
        "geometry": {
            "is_valid": shape.get("is_valid"),
            "solid_count": shape.get("solid_count"),
            "bbox_size": shape.get("bbox_size"),
            "volume": shape.get("volume"),
            "area": shape.get("area"),
            "faces": (report.get("topology") or {}).get("faces"),
            "cylinders": len((report.get("topology") or {}).get("cylinders") or []),
        },
    }


# ---------------------------------------------------------------------------
# model meshes (cached from experiment STEP files)
# ---------------------------------------------------------------------------
def execution_record(run_id: str, index: int) -> Dict[str, Any]:
    _, executions = _run_summary(run_id)
    if index < 0 or index >= len(executions):
        raise KeyError(index)
    return executions[index]


def gt_file_path(task_id: str, name: str, state_dir: Path) -> Optional[Path]:
    directory = _gt_dir(task_id, state_dir)
    target = (directory / name).resolve()
    if directory.resolve() in target.parents and target.exists():
        return target
    return None


def model_stl_path(run_id: str, task_id: str, index: int, state_dir: Path) -> Optional[Path]:
    path = run_path(run_id)
    executions = (_run_summary(run_id)[1])
    if index < 0 or index >= len(executions):
        return None
    record = executions[index]
    workdir = Path(record.get("workdir") or "")
    step = workdir / "model.step"
    if not step.exists():
        return None
    key = hashlib.sha1(f"{run_id}|{task_id}|{index}".encode("utf-8")).hexdigest()[:16]
    cache = state_dir / "cache" / "exp" / f"{key}.stl"
    if not cache.exists():
        cache.parent.mkdir(parents=True, exist_ok=True)
        from app.pipeline import export_stl

        export_stl(step, cache)
    return cache if cache.exists() else None


# ---------------------------------------------------------------------------
# logs (generator bullet ids, reflection, curator operations)
# ---------------------------------------------------------------------------
def _log_files(run_dir: Path) -> List[Path]:
    files: List[Path] = []
    for ace_dir in sorted(run_dir.glob("ace_run_*")):
        files.extend(sorted((ace_dir / "detailed_llm_logs").glob("*.json")))
    return files


def _parse_json_text(text: Any) -> Any:
    if not isinstance(text, str) or not text.strip():
        return None
    try:
        return json.loads(text)
    except ValueError:
        start = text.find("{")
        if start >= 0:
            try:
                return json.loads(text[start:])
            except ValueError:
                return None
    return None


def scan_task_logs(run_id: str, task_id: str) -> Dict[str, Any]:
    """Extract generator / reflector / curator records for one task."""
    run_dir = run_path(run_id)
    # log prompts are JSON-encoded inside the log record, so quotes are escaped;
    # match the bare id with an alphanumeric boundary instead.
    marker_re = re.compile(re.escape(task_id) + r"(?![0-9A-Za-z_\-])")
    result: Dict[str, Any] = {
        "generator": [],
        "reflector": [],
        "curator": [],
    }
    for path in _log_files(run_dir):
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        if marker_re.search(text) is None:
            continue
        record = _parse_json_text(text)
        if not isinstance(record, dict):
            continue
        role = record.get("role")
        response = _parse_json_text(record.get("response"))
        entry: Dict[str, Any] = {
            "file": path.name,
            "call_id": record.get("call_id"),
            "prompt_tokens": record.get("prompt_num_tokens"),
            "completion_tokens": record.get("response_num_tokens"),
        }
        if role == "generator":
            entry["program"] = (response or {}).get("final_answer", "") if isinstance(response, dict) else ""
            entry["bullet_ids"] = (response or {}).get("bullet_ids", []) if isinstance(response, dict) else []
            entry["reasoning"] = (response or {}).get("reasoning", "") if isinstance(response, dict) else ""
            result["generator"].append(entry)
        elif role == "reflector":
            if isinstance(response, dict):
                entry["reflection"] = response
            else:
                entry["reflection_text"] = str(record.get("response") or "")[:4000]
            result["reflector"].append(entry)
        elif role == "curator":
            if isinstance(response, dict):
                entry["reasoning"] = response.get("reasoning", "")
                ops = response.get("operations") or []
                entry["operations"] = [
                    {
                        "type": op.get("type"),
                        "section": op.get("section"),
                        "content": str(op.get("content") or "")[:600],
                    }
                    for op in ops
                    if isinstance(op, dict)
                ]
            else:
                entry["response_text"] = str(record.get("response") or "")[:4000]
            result["curator"].append(entry)
    return result


# ---------------------------------------------------------------------------
# playbook lookup for eval cases (entries the generator cited)
# ---------------------------------------------------------------------------
def _playbook_path_for_run(run_id: str) -> Optional[Path]:
    run_dir = run_path(run_id)
    config = None
    for ace_dir in run_dir.glob("ace_run_*"):
        rc = _load_json(ace_dir / "run_config.json")
        if isinstance(rc, dict):
            config = rc.get("config") or rc
            break
    path_value = (config or {}).get("initial_playbook_path")
    candidates: List[Path] = []
    if path_value:
        candidates.append(Path(path_value))
        candidates.append(ROOT / str(path_value))
        # assembled copies point at their own adapt dir which does not exist;
        # fall back to the original clean run directory
        text = str(path_value)
        for old in ("clean_main", "clean_ablations"):
            if old in text:
                alt = text.replace(old, "experiment_clean20")
                candidates.append(Path(alt))
                candidates.append(ROOT / alt)
    for candidate in candidates:
        try:
            if candidate.exists() and candidate.is_file():
                return candidate
        except OSError:
            continue
    return None


def _entries_for_bullets(run_id: str, bullet_ids: List[str]) -> List[Dict[str, Any]]:
    if not bullet_ids:
        return []
    playbook = _playbook_path_for_run(run_id)
    if playbook is None:
        return [{"id": bid, "section": None, "content": "(未找到该实验的 Playbook 快照)"} for bid in bullet_ids]
    try:
        from eval.cad.playbook import parse_entries

        entries = {
            entry["id"]: entry
            for entry in parse_entries(playbook.read_text(encoding="utf-8", errors="replace"))
        }
    except Exception:  # noqa: BLE001
        entries = {}
    result = []
    for bid in bullet_ids:
        entry = entries.get(str(bid))
        result.append(
            {
                "id": bid,
                "section": (entry or {}).get("section"),
                "content": (entry or {}).get("content") or "(该条目不在当前 Playbook 快照中)",
            }
        )
    return result


# ---------------------------------------------------------------------------
# case detail
# ---------------------------------------------------------------------------
def _execution_detail(
    run_id: str,
    task_id: str,
    index: int,
    record: Dict[str, Any],
    generator_logs: List[Dict[str, Any]],
) -> Dict[str, Any]:
    workdir = Path(record.get("workdir") or "")
    report = _load_json(workdir / "geometry_report.json", {}) or {}
    execution = _load_json(workdir / "execution.json", {}) or {}
    shape = report.get("shape") or {}
    topology = report.get("topology") or {}
    checks = (report.get("constraints") or {}).get("checks") or []
    program_path = workdir / "program.py"
    program = ""
    try:
        if program_path.exists():
            program = program_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        program = ""

    normalized = program.replace("\r\n", "\n").strip()
    matched_log = None
    for log in generator_logs:
        candidate = str(log.get("program") or "").replace("\r\n", "\n").strip()
        if candidate and candidate == normalized:
            matched_log = log
            break

    call_id = str((matched_log or {}).get("call_id") or "")
    label = "生成"
    if "gen_initial" in call_id:
        label = "初始生成"
    elif "post_reflect" in call_id:
        label = "反思后重生成"
    elif "post_curate" in call_id:
        label = "整理后生成"
    elif call_id.startswith("test_eval"):
        label = "测试生成"

    passed = _is_correct(record)
    exception = execution.get("exception") or (report.get("execution") or {}).get("exception")
    detail = {
        "index": index,
        "label": label,
        "call_id": call_id or None,
        "status": record.get("status"),
        "failure_type": record.get("failure_type"),
        "is_correct": passed,
        "constraints_passed": record.get("constraints_passed"),
        "failed_checks": record.get("failed_checks") or [],
        "checks": checks,
        "program": program,
        "program_sha256": record.get("program_sha256"),
        "exception": exception,
        "roundtrip": execution.get("roundtrip"),
        "geometry": {
            "is_valid": shape.get("is_valid"),
            "solid_count": shape.get("solid_count"),
            "bbox_size": shape.get("bbox_size"),
            "volume": shape.get("volume"),
            "area": shape.get("area"),
            "faces": topology.get("faces"),
            "edges": topology.get("edges"),
            "cylinders": len(topology.get("cylinders") or []),
        },
        "code_url": f"/api/experiments/file?run={run_id}&task_id={task_id}&exec={index}&name=program.py",
        "step_url": (
            f"/api/experiments/file?run={run_id}&task_id={task_id}&exec={index}&name=model.step"
            if (workdir / "model.step").exists()
            else None
        ),
        "stl_url": (
            f"/api/experiments/file?run={run_id}&task_id={task_id}&exec={index}&name=model.stl"
            if (workdir / "model.step").exists()
            else None
        ),
        "bullet_ids": (matched_log or {}).get("bullet_ids") or [],
        "duration_s": execution.get("child_duration_s"),
    }
    return detail


def _failure_reason(execution: Dict[str, Any]) -> str:
    if execution.get("is_correct"):
        return "通过（执行成功且全部几何约束满足）。"
    parts: List[str] = []
    status = execution.get("status")
    if status and status != "success":
        parts.append(f"执行未成功（status={status}）。")
    exception = execution.get("exception")
    if isinstance(exception, dict):
        message = exception.get("message") or ""
        parts.append(f"异常：{exception.get('type', '')}: {message}".strip(": "))
    failed = execution.get("failed_checks") or []
    if failed:
        parts.append("未通过的约束：" + "、".join(str(name) for name in failed))
    return " ".join(parts) or "未通过检查。"


def case_detail(run_id: str, task_id: str, state_dir: Path) -> Dict[str, Any]:
    run_dir = run_path(run_id)
    parsed = split_run_id(run_id)
    _, executions = _run_summary(run_id)
    registry = task_registry()
    entries = _task_entries(executions)
    selected = next((item for item in entries if item[0] == task_id), None)
    if selected is None:
        raise KeyError(task_id)
    _, indices, final_index = selected
    task = registry.get(task_id) or {}

    logs = scan_task_logs(run_id, task_id)
    execution_details = [
        _execution_detail(run_id, task_id, index, executions[index], logs["generator"])
        for index in indices
    ]
    final = next(detail for detail in execution_details if detail["index"] == final_index)

    # bullet ids cited by the generator (usually for eval-only runs)
    bullet_ids: List[str] = []
    for log in logs["generator"]:
        for bid in log.get("bullet_ids") or []:
            if bid not in bullet_ids:
                bullet_ids.append(bid)
    used_entries = _entries_for_bullets(run_id, bullet_ids)

    ground_truth = ensure_gt(task, state_dir) if task else {
        "available": False,
        "reason": "task_id 不在任务数据文件中（无法读取 GT 约束/参考程序）",
    }

    return {
        "run": {
            "id": run_id,
            "experiment": parsed[0],
            "group": parsed[1],
            "repeat": parsed[2],
            "phase": parsed[3],
        },
        "task": {
            "task_id": task_id,
            "instruction": task.get("instruction") or "",
            "family": (task.get("metadata") or {}).get("family"),
            "difficulty": (task.get("metadata") or {}).get("difficulty"),
            "source": (task.get("metadata") or {}).get("source"),
            "split": (task.get("metadata") or {}).get("split"),
            "constraints": task.get("constraints") or {},
            "metadata": task.get("metadata") or {},
        },
        "ground_truth": ground_truth,
        "executions": execution_details,
        "final_index": final_index,
        "failure_reason": _failure_reason(final),
        "reflections": logs["reflector"],
        "curator_operations": logs["curator"],
        "used_entries": used_entries,
        "playbook_used": bool(used_entries),
    }
