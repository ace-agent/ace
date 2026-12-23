"""ACE4CAD Studio web server (aiohttp).

Run from the repository root::

    & C:\\ProgramData\\anaconda3\\envs\\cad_agent\\python.exe -m app.server --port 8000

Endpoints
---------
GET  /                         frontend
POST /api/generate             {"instruction", "adapt", "profile"} -> {"job_id"}
GET  /api/jobs/{job_id}        job status / progress / result
GET  /api/playbook             current playbook summary (entries, sections)
GET  /api/history              previous runs (newest first)
GET  /api/runs/{run_id}        full record of one run
GET  /api/runs/{run_id}/{file} program.py | model.step | model.stl | geometry_report.json

The app writes only under ``app/state/``; experiment outputs (``results/``) are
read-only for the web layer.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from datetime import datetime, timezone
import sys
import time
import uuid
from pathlib import Path
from typing import Any, Dict, Optional

from aiohttp import web

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import experiments  # noqa: E402
from app import pipeline  # noqa: E402

# ACE prints emoji; on a GBK console that raises UnicodeEncodeError and would
# kill a request mid-curation. Reconfigure once at import time.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001 - not a real console (e.g. redirected)
        pass

STATIC_DIR = ROOT / "app" / "static"
FILE_WHITELIST = {
    "program.py",
    "model.step",
    "model.stl",
    "preview_views.png",
    "geometry_report.json",
    "execution.json",
}


class JobStore:
    def __init__(self, max_jobs: int = 200):
        self.jobs: Dict[str, Dict[str, Any]] = {}
        self.max_jobs = max_jobs

    def create(self) -> Dict[str, Any]:
        job = {
            "id": uuid.uuid4().hex[:12],
            "state": "queued",
            "stage": "queued",
            "message": "",
            "created": time.time(),
            "result": None,
            "error": None,
        }
        self.jobs[job["id"]] = job
        if len(self.jobs) > self.max_jobs:
            oldest = sorted(self.jobs.values(), key=lambda item: item["created"])[: len(self.jobs) - self.max_jobs]
            for item in oldest:
                self.jobs.pop(item["id"], None)
        return job


JOBS = JobStore()


async def index(request: web.Request) -> web.FileResponse:
    return web.FileResponse(STATIC_DIR / "index.html")


async def api_generate(request: web.Request) -> web.Response:
    try:
        payload = await request.json()
    except Exception:  # noqa: BLE001
        return web.json_response({"error": "invalid JSON body"}, status=400)

    instruction = str(payload.get("instruction") or "").strip()
    if not instruction:
        return web.json_response({"error": "instruction is required"}, status=400)
    if len(instruction) > 4000:
        return web.json_response({"error": "instruction is too long (max 4000 chars)"}, status=400)

    adapt = bool(payload.get("adapt", True))
    profile = str(payload.get("profile") or "default")
    visual_review = bool(payload.get("visual_review", False))
    try:
        top_k = int(payload.get("top_k", 12))
    except (TypeError, ValueError):
        top_k = 12
    try:
        attempts = int(payload.get("attempts", 3))
    except (TypeError, ValueError):
        attempts = 3
    attempts = max(1, min(attempts, 8))
    state_dir = Path(request.app["state_dir"])

    job = JOBS.create()

    def progress(stage: str, message: str) -> None:
        job["stage"] = stage
        job["message"] = message
        if job["state"] in ("queued",):
            job["state"] = "running"

    async def runner() -> None:
        job["state"] = "running"
        try:
            result = await asyncio.to_thread(
                pipeline.generate_and_adapt,
                instruction,
                adapt=adapt,
                profile=profile,
                state_dir=state_dir,
                progress=progress,
                max_attempts=attempts,
                top_k=top_k,
                visual_review=visual_review,
            )
            job["result"] = result
            job["state"] = "done"
            job["stage"] = "done"
        except Exception as exc:  # noqa: BLE001 - surface the error to the UI
            job["state"] = "error"
            job["error"] = f"{type(exc).__name__}: {exc}"
            try:
                error_log = state_dir / "errors.jsonl"
                error_log.parent.mkdir(parents=True, exist_ok=True)
                with error_log.open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps({
                        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                        "job_id": job["id"],
                        "instruction": instruction,
                        "adapt": adapt,
                        "profile": profile,
                        "attempts": attempts,
                        "error": job["error"],
                    }, ensure_ascii=False) + "\n")
            except OSError:
                pass

    asyncio.create_task(runner())
    return web.json_response({"job_id": job["id"]})


async def api_job(request: web.Request) -> web.Response:
    job = JOBS.jobs.get(request.match_info["job_id"])
    if job is None:
        return web.json_response({"error": "job not found"}, status=404)
    return web.json_response(job)


async def api_playbook(request: web.Request) -> web.Response:
    state_dir = Path(request.app["state_dir"])
    summary = pipeline.load_playbook_summary(state_dir)
    return web.json_response(summary)


async def api_history(request: web.Request) -> web.Response:
    state_dir = Path(request.app["state_dir"])
    items = pipeline.load_history(state_dir, limit=100)
    # trim the heavy fields for the list view
    light = [
        {
            "run_id": item.get("run_id"),
            "created_at": item.get("created_at"),
            "instruction": item.get("instruction"),
            "status": item.get("status"),
            "is_correct": item.get("is_correct"),
            "stl_url": item.get("stl_url"),
            "playbook": {"operations": (item.get("playbook") or {}).get("operations")},
        }
        for item in items
    ]
    return web.json_response({"items": light})


async def api_run(request: web.Request) -> web.Response:
    state_dir = Path(request.app["state_dir"])
    record = pipeline.find_run(request.match_info["run_id"], state_dir)
    if record is None:
        return web.json_response({"error": "run not found"}, status=404)
    return web.json_response(record)


async def api_delete_run(request: web.Request) -> web.Response:
    state_dir = Path(request.app["state_dir"])
    run_id = request.match_info["run_id"]
    try:
        result = await asyncio.to_thread(pipeline.delete_run, run_id, state_dir)
    except KeyError:
        return web.json_response({"error": "run not found"}, status=404)
    except Exception as exc:  # noqa: BLE001
        return web.json_response({"error": f"{type(exc).__name__}: {exc}"}, status=500)
    return web.json_response(result)


async def api_run_file(request: web.Request) -> web.Response:
    state_dir = Path(request.app["state_dir"])
    record = pipeline.find_run(request.match_info["run_id"], state_dir)
    if record is None:
        return web.json_response({"error": "run not found"}, status=404)
    filename = request.match_info["filename"]
    if filename not in FILE_WHITELIST:
        return web.json_response({"error": "file not allowed"}, status=404)
    target = Path(record.get("workdir") or "") / filename
    if not target.exists():
        return web.json_response({"error": f"{filename} not found"}, status=404)
    return web.FileResponse(target)


EXPERIMENT_FILES = {"program.py", "model.step", "geometry_report.json", "execution.json"}
GT_FILES = {"program.py", "model.step", "model.stl"}


async def experiments_page(request: web.Request) -> web.FileResponse:
    return web.FileResponse(STATIC_DIR / "experiments.html")


async def api_experiments(request: web.Request) -> web.Response:
    runs = await asyncio.to_thread(experiments.discover_runs)
    return web.json_response({"runs": runs})


async def api_experiment_cases(request: web.Request) -> web.Response:
    run_id = request.query.get("run") or ""
    if not run_id:
        return web.json_response({"error": "run is required"}, status=400)
    try:
        payload = await asyncio.to_thread(experiments.list_cases, run_id)
    except KeyError:
        return web.json_response({"error": "run not found"}, status=404)
    return web.json_response(payload)


async def api_experiment_case(request: web.Request) -> web.Response:
    run_id = request.query.get("run") or ""
    task_id = request.query.get("task_id") or ""
    if not (run_id and task_id):
        return web.json_response({"error": "run and task_id are required"}, status=400)
    state_dir = Path(request.app["state_dir"])
    try:
        payload = await asyncio.to_thread(experiments.case_detail, run_id, task_id, state_dir)
    except KeyError:
        return web.json_response({"error": "case not found"}, status=404)
    except Exception as exc:  # noqa: BLE001
        return web.json_response({"error": f"{type(exc).__name__}: {exc}"}, status=500)
    return web.json_response(payload)


async def api_experiment_file(request: web.Request) -> web.Response:
    run_id = request.query.get("run") or ""
    task_id = request.query.get("task_id") or ""
    name = request.query.get("name") or ""
    try:
        index = int(request.query.get("exec", "-1"))
    except ValueError:
        index = -1
    if not (run_id and task_id) or name not in (EXPERIMENT_FILES | {"model.stl"}):
        return web.json_response({"error": "bad request"}, status=400)
    state_dir = Path(request.app["state_dir"])
    try:
        if name == "model.stl":
            target = await asyncio.to_thread(experiments.model_stl_path, run_id, task_id, index, state_dir)
        else:
            record = experiments.execution_record(run_id, index)
            workdir = Path(record.get("workdir") or "").resolve()
            target = (workdir / name).resolve()
            if workdir not in target.parents or not target.exists():
                target = None
    except KeyError:
        target = None
    if target is None or not target.exists():
        return web.json_response({"error": f"{name} not found"}, status=404)
    return web.FileResponse(target)


async def api_experiment_gt(request: web.Request) -> web.Response:
    task_id = request.query.get("task_id") or ""
    name = request.query.get("name") or ""
    if not task_id or name not in GT_FILES:
        return web.json_response({"error": "bad request"}, status=400)
    state_dir = Path(request.app["state_dir"])
    task = experiments.task_registry().get(task_id)
    if task is None:
        return web.json_response({"error": "unknown task"}, status=404)
    info = await asyncio.to_thread(experiments.ensure_gt, task, state_dir)
    if not info.get("available"):
        return web.json_response({"error": info.get("reason") or "GT unavailable"}, status=404)
    target = experiments.gt_file_path(task_id, name, state_dir)
    if target is None:
        return web.json_response({"error": f"{name} not found"}, status=404)
    return web.FileResponse(target)


async def api_health(request: web.Request) -> web.Response:
    return web.json_response({"ok": True, "time": time.time()})


def create_app(state_dir: Path) -> web.Application:
    app = web.Application()
    app["state_dir"] = str(Path(state_dir))
    pipeline.ensure_state(Path(state_dir))

    app.add_routes(
        [
            web.get("/", index),
            web.get("/api/health", api_health),
            web.get("/experiments", experiments_page),
            web.get("/api/experiments", api_experiments),
            web.get("/api/experiments/cases", api_experiment_cases),
            web.get("/api/experiments/case", api_experiment_case),
            web.get("/api/experiments/file", api_experiment_file),
            web.get("/api/experiments/gt", api_experiment_gt),
            web.post("/api/generate", api_generate),
            web.get("/api/jobs/{job_id}", api_job),
            web.get("/api/playbook", api_playbook),
            web.get("/api/history", api_history),
            web.get("/api/runs/{run_id}", api_run),
            web.delete("/api/runs/{run_id}", api_delete_run),
            web.get("/api/runs/{run_id}/{filename}", api_run_file),
        ]
    )
    app.router.add_static("/static", STATIC_DIR)
    return app


def main() -> int:
    parser = argparse.ArgumentParser(description="ACE4CAD Studio web UI")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--state-dir", default=str(pipeline.STATE_DIR))
    parser.add_argument("--reseed", action="store_true",
                        help="replace the app playbook with the latest adapted snapshot")
    args = parser.parse_args()

    if args.reseed:
        pipeline.ensure_state(Path(args.state_dir), reseed=True)
        print("playbook reseeded from:", pipeline.find_seed_playbook())
    print(f"ACE4CAD Studio: http://{args.host}:{args.port}")
    app = create_app(Path(args.state_dir))
    web.run_app(app, host=args.host, port=args.port, print=None)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
