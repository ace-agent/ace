"""Validate new task JSONL files (and optionally a data config) before handing
them over for experiments.

Usage (PowerShell)::

    & C:\\ProgramData\\anaconda3\\envs\\cad_agent\\python.exe scripts\\validate_task_file.py `
        data\\external\\my_dataset\\tasks.jsonl `
        --config data\\external\\my_dataset\\config.json

Checks performed:
* every line is a JSON object accepted by ``cadkit.task_schema.CadTask``
  (required fields, allowed top-level keys, units / output_format values);
* task ids are unique (within a file and across all files given);
* ``instruction`` is non-empty;
* known constraint keys have the expected shape (unknown keys are reported as
  warnings because the validator ignores them silently);
* when ``--config`` is given: every referenced data path exists.

Exit code 0 when no errors were found, 1 otherwise.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Set

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from cadkit.task_schema import CadTask, TaskValidationError  # noqa: E402

KNOWN_CONSTRAINTS = {
    "require_non_null",
    "require_valid_shape",
    "expected_solid_count",
    "bbox_size",
    "volume",
    "area",
    "holes",
    "through_all",
    "wall_thickness",
    "topology",
}


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _check_constraints(task_id: str, constraints: Any) -> List[str]:
    warnings: List[str] = []
    if not isinstance(constraints, dict):
        return [f"{task_id}: 'constraints' must be an object"]
    for key in constraints:
        if key not in KNOWN_CONSTRAINTS:
            warnings.append(f"{task_id}: unknown constraint key {key!r} (ignored by the validator)")

    bbox = constraints.get("bbox_size")
    if bbox is not None:
        if not isinstance(bbox, dict):
            warnings.append(f"{task_id}: bbox_size must be an object")
        else:
            for axis in ("x", "y", "z"):
                if axis in bbox and not _is_number(bbox[axis]):
                    warnings.append(f"{task_id}: bbox_size.{axis} must be a number")

    for key in ("volume", "area"):
        spec = constraints.get(key)
        if spec is not None and (not isinstance(spec, dict) or not _is_number(spec.get("target"))):
            warnings.append(f"{task_id}: {key} must be {{'target': number, ...}}")

    holes = constraints.get("holes")
    if holes is not None:
        if not isinstance(holes, dict):
            warnings.append(f"{task_id}: holes must be an object")
        else:
            groups = holes.get("groups")
            if groups is not None:
                if not isinstance(groups, list):
                    warnings.append(f"{task_id}: holes.groups must be a list")
                else:
                    for index, group in enumerate(groups):
                        _check_hole_group(task_id, f"holes.groups[{index}]", group, warnings)
            else:
                _check_hole_group(task_id, "holes", holes, warnings)

    topology = constraints.get("topology")
    if topology is not None:
        if not isinstance(topology, dict):
            warnings.append(f"{task_id}: topology must be an object")
        elif "cylinders" in topology and not isinstance(topology["cylinders"], int):
            warnings.append(f"{task_id}: topology.cylinders must be an integer")

    if "through_all" in constraints and not isinstance(constraints["through_all"], bool):
        warnings.append(f"{task_id}: through_all must be a boolean")
    return warnings


def _check_hole_group(task_id: str, label: str, group: Any, warnings: List[str]) -> None:
    if not isinstance(group, dict):
        warnings.append(f"{task_id}: {label} must be an object")
        return
    if "diameter" in group and not _is_number(group["diameter"]):
        warnings.append(f"{task_id}: {label}.diameter must be a number")
    if "count" in group and not isinstance(group["count"], int):
        warnings.append(f"{task_id}: {label}.count must be an integer")
    positions = group.get("positions")
    if positions is not None:
        if not isinstance(positions, list):
            warnings.append(f"{task_id}: {label}.positions must be a list of [x, y] or [x, y, z]")
        else:
            for pos in positions:
                if not (isinstance(pos, (list, tuple)) and len(pos) in (2, 3) and all(_is_number(v) for v in pos)):
                    warnings.append(f"{task_id}: {label}.positions entries must be [x, y] or [x, y, z] numbers")
                    break
    if "through" in group and not isinstance(group["through"], bool):
        warnings.append(f"{task_id}: {label}.through must be a boolean")


def validate_task_file(path: Path, seen_ids: Set[str]) -> Dict[str, Any]:
    errors: List[str] = []
    warnings: List[str] = []
    count = 0
    if not path.exists():
        return {"path": str(path), "tasks": 0, "errors": [f"file not found: {path}"], "warnings": []}
    for lineno, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        count += 1
        try:
            raw = json.loads(line)
        except ValueError as exc:
            errors.append(f"line {lineno}: invalid JSON ({exc})")
            continue
        try:
            task = CadTask.from_dict(raw)
        except TaskValidationError as exc:
            for error in exc.errors:
                errors.append(f"line {lineno}: {error}")
            continue
        if task.task_id in seen_ids:
            errors.append(f"line {lineno}: duplicated task_id {task.task_id!r}")
        seen_ids.add(task.task_id)
        warnings.extend(_check_constraints(task.task_id, raw.get("constraints")))
    return {"path": str(path), "tasks": count, "errors": errors, "warnings": warnings}


def validate_config(path: Path) -> List[str]:
    errors: List[str] = []
    try:
        config = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        return [f"cannot read config {path}: {exc}"]
    if not isinstance(config, dict):
        return [f"{path}: config must be a JSON object"]
    for task_name, entry in config.items():
        if not isinstance(entry, dict):
            errors.append(f"{path}: dataset {task_name!r} must be an object")
            continue
        if not any(key in entry for key in ("train_data", "val_data", "test_data")):
            errors.append(f"{path}: dataset {task_name!r} has no train_data/val_data/test_data")
        for key in ("train_data", "val_data", "test_data"):
            value = entry.get(key)
            if not value:
                continue
            data_path = Path(value)
            if not data_path.is_absolute():
                data_path = REPO_ROOT / data_path
            if not data_path.exists():
                errors.append(f"{path}: {task_name}.{key} not found: {value}")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate task JSONL files / data config")
    parser.add_argument("files", nargs="+", help="task JSONL file(s)")
    parser.add_argument("--config", default=None, help="optional data config JSON to check")
    args = parser.parse_args()

    seen: Set[str] = set()
    any_error = False
    for name in args.files:
        report = validate_task_file(Path(name), seen)
        print(f"[{report['path']}] tasks={report['tasks']} errors={len(report['errors'])} warnings={len(report['warnings'])}")
        for warning in report["warnings"]:
            print("  WARN ", warning)
        for error in report["errors"]:
            print("  ERROR", error)
        any_error = any_error or bool(report["errors"])

    if args.config:
        config_errors = validate_config(Path(args.config))
        print(f"[config {args.config}] errors={len(config_errors)}")
        for error in config_errors:
            print("  ERROR", error)
        any_error = any_error or bool(config_errors)

    print("OK" if not any_error else "FAILED: fix the errors above")
    return 1 if any_error else 0


if __name__ == "__main__":
    raise SystemExit(main())
