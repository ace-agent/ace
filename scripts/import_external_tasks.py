"""Convert an external text->CadQuery dataset into ACE4CAD task records.

The importer is deliberately conservative:

1. the generated code is executed through ``cadkit.executor`` (sandboxed
   subprocess, policy-checked) - never in this process;
2. constraints are **derived from the reference geometry** with
   ``cadkit.features``, so the task is gradable even when the description is
   only loosely worded;
3. records that fail to execute, produce an invalid shape or an absurd bounding
   box are dropped and counted by reason.

Usage (PowerShell)::

    # inspect a downloaded slice
    & C:\\ProgramData\\anaconda3\\envs\\cad_agent\\python.exe scripts\\import_external_tasks.py `
        --input data\\external\\t2cq_test_head.jsonl --out eval\\cad\\data\\external_t2cq.jsonl --limit 50

Expected input: JSONL with ``{"input": <description>, "output": <CadQuery code>}``
(Text-to-CadQuery / Text2CAD style). ``description``/``code`` and
``text``/``program`` are also accepted.

Licensing: the upstream dataset (Text2CAD / Text-to-CadQuery) is
CC BY-NC-SA 4.0. Records produced here keep ``metadata.license`` and
``metadata.source`` so derived files can be attributed and excluded from any
commercial release.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from cadkit.executor import execute_program, make_run_dir  # noqa: E402
from cadkit.features import derive_constraints_from_report  # noqa: E402
from cadkit.sandbox import check_program_source  # noqa: E402
from cadkit.task_schema import CadTask  # noqa: E402

# Text2CAD/DeepCAD models are normalised to a ~unit box and the descriptions speak
# in metres, so the importer works in "unit" scale by default (see --units).
MAX_BBOX_MM = 5000.0
MIN_BBOX_MM = 0.5
MIN_BBOX_UNIT = 1e-4
_CODE_FENCE = re.compile(r"```(?:python)?\s*(.*?)\s*```", re.DOTALL)


def _first(record: Dict[str, Any], *names: str) -> Optional[str]:
    for name in names:
        value = record.get(name)
        if isinstance(value, str) and value.strip():
            return value
    return None


def clean_code(code: str) -> str:
    """Strip markdown fences and leading prose from a generated program."""
    match = _CODE_FENCE.search(code)
    if match:
        code = match.group(1)
    lines = code.splitlines()
    # drop lines before the first import / assignment
    for index, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith(("import ", "from ")) or stripped.startswith("result"):
            lines = lines[index:]
            break
    return "\n".join(lines).strip() + "\n"


def import_record(
    record: Dict[str, Any],
    *,
    index: int,
    run_root: Path,
    timeout_s: float,
    source: str,
    license_name: str,
    units: str = "mm",
) -> Dict[str, Any]:
    """Convert one external record, or explain why it was dropped."""
    description = _first(record, "input", "description", "text", "instruction")
    code = _first(record, "output", "code", "program", "cadquery")
    if not description or not code:
        return {"status": "rejected", "reason": "missing_description_or_code"}
    if len(description) > 4000:
        return {"status": "rejected", "reason": "description_too_long"}

    program = clean_code(code)
    task_id = f"ext-{index:05d}"
    dummy = CadTask(task_id=task_id, instruction=description, constraints={})
    workdir = make_run_dir(run_root, prefix=task_id)
    result = execute_program(
        program, task=dummy, workdir=workdir, timeout_s=timeout_s, verify_roundtrip=False
    )
    if result["status"] != "success":
        return {"status": "rejected", "reason": f"execution:{result['status']}"}

    report = result["report"]
    shape = report.get("shape") or {}
    if shape.get("is_null") or not shape.get("is_valid"):
        return {"status": "rejected", "reason": "invalid_shape"}
    bbox = shape.get("bbox_size") or []
    lower = MIN_BBOX_MM if units == "mm" else MIN_BBOX_UNIT
    upper = MAX_BBOX_MM if units == "mm" else 10.0
    if len(bbox) != 3 or max(bbox) > upper or min(bbox) < lower:
        return {"status": "rejected", "reason": f"implausible_bbox:{bbox}"}

    derived = derive_constraints_from_report(report)
    constraints = {
        "expected_solid_count": shape["solid_count"],
        "bbox_size": {
            "x": round(bbox[0], 6),
            "y": round(bbox[1], 6),
            "z": round(bbox[2], 6),
        },
        "volume": {"target": round(shape["volume"], 6)},
    }
    constraints.update(derived)

    task = {
        "task_id": task_id,
        "instruction": description.strip(),
        "units": units,
        "coordinate_system": {"origin": "as_built", "axes": {"x": "x", "y": "y", "z": "z"}},
        "constraints": constraints,
        "tolerances": (
            {"length": 0.05, "volume_rel": 0.002}
            if units == "mm"
            else {"length": 0.001, "volume_rel": 0.002}
        ),
        "output_format": "step",
        "metadata": {
            "family": "external",
            "difficulty": "external",
            "tags": ["external", source],
            "split": "external",
            "source": source,
            "license": license_name,
            "constraints_derived": sorted(derived),
            "reference_program_sha256": hashlib.sha256(program.encode("utf-8")).hexdigest(),
            "ground_truth_method": "reference CadQuery program executed; constraints derived by cadkit.features",
        },
    }
    return {"status": "ok", "task": task}


def main() -> int:
    parser = argparse.ArgumentParser(description="Import external text->CadQuery data")
    parser.add_argument("--input", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--timeout", type=float, default=60.0)
    parser.add_argument("--source", default="Text-to-CadQuery")
    parser.add_argument("--license", dest="license_name", default="CC BY-NC-SA 4.0")
    parser.add_argument("--units", default="m",
                        help="unit of the external models (Text2CAD uses a normalised ~unit box)")
    parser.add_argument("--run-root", default=str(REPO_ROOT / ".scratch" / "external_runs"))
    args = parser.parse_args()

    records: List[Dict[str, Any]] = []
    for line in Path(args.input).read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            records.append(json.loads(line))
        except json.JSONDecodeError:
            continue

    run_root = Path(args.run_root)
    run_root.mkdir(parents=True, exist_ok=True)
    kept: List[Dict[str, Any]] = []
    rejections: Dict[str, int] = {}

    for index, record in enumerate(records[: args.limit]):
        outcome = import_record(
            record,
            index=index,
            run_root=run_root,
            timeout_s=args.timeout,
            source=args.source,
            license_name=args.license_name,
            units=args.units,
        )
        if outcome["status"] == "ok":
            kept.append(outcome["task"])
        else:
            rejections[outcome["reason"]] = rejections.get(outcome["reason"], 0) + 1
        if (index + 1) % 10 == 0:
            print(f"  processed {index + 1}/{min(len(records), args.limit)} | kept {len(kept)}")

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        "\n".join(json.dumps(task, ensure_ascii=False, sort_keys=True) for task in kept) + "\n",
        encoding="utf-8",
    )

    print(f"\nread {len(records)} records, imported {len(kept)} -> {out_path}")
    if rejections:
        print("rejections:", json.dumps(rejections, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
