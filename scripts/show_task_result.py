"""Inspect one experiment case: model output vs ground-truth constraints.

Usage (PowerShell example)::

    # list all cases of an evaluation with pass/fail
    & python scripts\\show_task_result.py `
        --summary results\\clean_main\\B4\\r1\\eval\\cad_execution_summary.json

    # full details for one task (instruction, program, checks expected vs actual)
    & python scripts\\show_task_result.py `
        --summary results\\clean_main\\B4\\r1\\eval\\cad_execution_summary.json `
        --task-id gen-hard_housing-0002 `
        --tasks data\\curated\\hard_test30.jsonl

Ground truth comes from the task definition (bbox / volume / area / holes / topology).
The geometry report inside the run directory stores every check as
``{name, passed, expected, actual}`` so the comparison is explicit.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parents[1]


def load_json(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return default


def load_tasks(path: Optional[Path]) -> Dict[str, Dict[str, Any]]:
    if not path or not path.exists():
        return {}
    tasks: Dict[str, Dict[str, Any]] = {}
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if line:
            task = json.loads(line)
            tasks[task["task_id"]] = task
    return tasks


def short(value: Any, limit: int = 110) -> str:
    text = json.dumps(value, ensure_ascii=False) if not isinstance(value, str) else value
    text = text.replace("\n", " ")
    return text if len(text) <= limit else text[: limit - 3] + "..."


def print_list(executions: List[Dict[str, Any]]) -> None:
    print(f"{'task_id':32s} {'status':22s} {'pass':5s} failed_checks")
    print("-" * 100)
    for record in executions:
        failed = record.get("failed_checks") or []
        print(
            f"{record.get('task_id',''):32s} {str(record.get('status','')):22s} "
            f"{'PASS' if record.get('constraints_passed') is True else 'FAIL':5s} "
            f"{', '.join(failed) if failed else '-'}"
        )


def print_case(
    record: Dict[str, Any],
    task: Optional[Dict[str, Any]],
    show_program: bool = True,
) -> None:
    workdir = Path(record.get("workdir") or "")
    report = load_json(workdir / "geometry_report.json", {}) or {}
    execution = load_json(workdir / "execution.json", {}) or {}

    print(f"task_id            : {record.get('task_id')}")
    print(f"status             : {record.get('status')}  (failure_type={record.get('failure_type')})")
    print(f"constraints_passed : {record.get('constraints_passed')}")
    print(f"failed_checks      : {record.get('failed_checks')}")
    print(f"workdir            : {workdir}")
    print()

    instruction = (task or {}).get("instruction")
    if instruction:
        print("=== instruction ===")
        print(instruction)
        print()

    constraints = (task or {}).get("constraints") or {}
    if constraints:
        print("=== ground-truth constraints (task definition) ===")
        for key in ("expected_solid_count", "bbox_size", "volume", "area", "holes", "wall_thickness", "topology"):
            if key in constraints:
                print(f"  {key}: {short(constraints[key], 300)}")
        print()

    checks = (report.get("constraints") or {}).get("checks") or []
    if checks:
        print("=== checks: expected (GT) vs actual (model geometry) ===")
        print(f"{'check':34s} {'result':6s} {'expected':52s} actual")
        print("-" * 140)
        for check in checks:
            mark = "PASS" if check.get("passed") else "FAIL"
            print(
                f"{str(check.get('name','')):34s} {mark:6s} "
                f"{short(check.get('expected'), 52):52s} {short(check.get('actual'), 52)}"
            )
        print()

    exception = execution.get("exception") or report.get("execution", {}).get("exception")
    if exception:
        print("=== exception ===")
        print(short(exception, 500))
        print()

    program = load_json_text(workdir / "program.py")
    if show_program and program:
        print("=== model program (program.py) ===")
        print(program)
        print()

    print("Related files:")
    for name in ("program.py", "model.step", "geometry_report.json", "execution.json", "task.json"):
        target = workdir / name
        if target.exists():
            print(f"  {target}  ({target.stat().st_size} bytes)")


def load_json_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def main() -> int:
    parser = argparse.ArgumentParser(description="Show a case: program, status and GT check comparison")
    parser.add_argument("--summary", required=True,
                        help="path to cad_execution_summary.json of an eval/adapt run")
    parser.add_argument("--task-id", default=None)
    parser.add_argument("--tasks", default=None,
                        help="task JSONL with instructions (e.g. data/curated/hard_test30.jsonl)")
    parser.add_argument("--no-program", action="store_true")
    args = parser.parse_args()

    summary = load_json(Path(args.summary), {}) or {}
    executions = summary.get("executions") or []
    if not executions:
        print(f"no executions in {args.summary}")
        return 1

    if not args.task_id:
        print_list(executions)
        print("\nPass --task-id <id> --tasks <jsonl> for the full case (instruction, program, expected vs actual checks).")
        return 0

    record = next((item for item in executions if item.get("task_id") == args.task_id), None)
    if record is None:
        print(f"task {args.task_id!r} not found in summary")
        return 1

    tasks = load_tasks(Path(args.tasks)) if args.tasks else {}
    print_case(record, tasks.get(args.task_id), show_program=not args.no_program)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
