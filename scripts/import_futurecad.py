"""Import the user-curated FutureCAD subset (raw ``input``/``output`` pairs).

The raw file is ``data/FutureCAD/FutureCAD.jsonl`` (50 records, fields
``input`` = natural-language description, ``output`` = CadQuery reference
program).  This wrapper:

* normalises the five reference programs that use
  ``__import__('copy').deepcopy(...)`` into ``import copy`` + ``copy.deepcopy``
  (the sandbox now allows importing ``copy``);
* executes each reference program through the shared sandboxed executor and
  derives constraints from the measured geometry (delegated to
  ``scripts/import_external_tasks.import_record``);
* renames task ids to ``fc-0000`` ... and stores the reference program in the
  private metadata field ``_reference_program`` so the experiment-cases page
  can rebuild the ground-truth code/mesh later;
* writes a per-record report (kept / rejected and the reason).

Output task records are written in the standard ACE4CAD task JSONL format, e.g.
``data/curated/futurecad_50.jsonl``.  These are local-only data (data/curated is
gitignored).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.import_external_tasks import clean_code, import_record  # noqa: E402

_COPY_IMPORT_RE = re.compile(r"__import__\(\s*['\"]copy['\"]\s*\)\s*\.deepcopy\(")

SOURCE = "FutureCAD (Li et al., 2026), user-curated 50-task subset"
LICENSE = "CC BY 4.0"


def normalize_reference_code(code: str) -> str:
    """Replace ``__import__('copy').deepcopy(...)`` by an explicit import."""
    text = _COPY_IMPORT_RE.sub("copy.deepcopy(", code or "")
    if "copy.deepcopy(" in text and not re.search(r"(?m)^\s*import\s+copy\b", text):
        text = "import copy\n" + text
    # FutureCAD reference programs assign the final geometry to ``model`` while
    # the ACE4CAD sandbox expects a top-level variable named ``result``.
    if not re.search(r"(?m)^\s*result\s*=", text) and re.search(r"(?m)^\s*model\s*=", text):
        text = text.rstrip() + "\n\nresult = model\n"
    return text


def main() -> int:
    parser = argparse.ArgumentParser(description="Import the FutureCAD 50-task subset")
    parser.add_argument("--input", default=str(REPO_ROOT / "data" / "FutureCAD" / "FutureCAD.jsonl"))
    parser.add_argument("--out", default=str(REPO_ROOT / "data" / "curated" / "futurecad_50.jsonl"))
    parser.add_argument("--report", default=str(REPO_ROOT / "data" / "curated" / "futurecad_import_report.json"))
    parser.add_argument("--run-root", default=str(REPO_ROOT / ".scratch" / "futurecad_import_runs"))
    parser.add_argument("--timeout", type=float, default=180.0)
    parser.add_argument("--limit", type=int, default=None)
    args = parser.parse_args()

    input_path = Path(args.input)
    raw_lines = input_path.read_text(encoding="utf-8-sig").splitlines()
    records = [json.loads(line) for line in raw_lines if line.strip()]
    if args.limit:
        records = records[: args.limit]

    run_root = Path(args.run_root)
    run_root.mkdir(parents=True, exist_ok=True)

    kept: List[Dict[str, Any]] = []
    report: List[Dict[str, Any]] = []
    from collections import Counter

    reasons: Counter = Counter()
    for index, record in enumerate(records):
        if not isinstance(record, dict) or "input" not in record or "output" not in record:
            report.append({"index": index, "task_id": None, "status": "rejected", "reason": "missing_input_or_output"})
            reasons["missing_input_or_output"] += 1
            continue
        prepared = dict(record)
        try:
            prepared["output"] = normalize_reference_code(str(record["output"]))
        except Exception as exc:  # noqa: BLE001
            report.append({"index": index, "task_id": None, "status": "rejected", "reason": f"normalise:{exc}"})
            reasons["normalise_error"] += 1
            continue
        outcome = import_record(
            prepared,
            index=index,
            run_root=run_root,
            timeout_s=args.timeout,
            source=SOURCE,
            license_name=LICENSE,
            units="mm",
        )
        if outcome["status"] != "ok":
            reason = outcome.get("reason") or "unknown"
            report.append({"index": index, "task_id": None, "status": "rejected", "reason": reason})
            reasons[reason] += 1
            print(f"[{index:02d}] REJECTED {reason}")
            continue
        task = outcome["task"]
        task_id = f"fc-{index:04d}"
        task["task_id"] = task_id
        metadata = task.setdefault("metadata", {})
        metadata.update(
            {
                "family": "futurecad",
                "difficulty": "external",
                "split": "unassigned",
                "tags": ["external", "FutureCAD"],
                "source": SOURCE,
                "license": LICENSE,
                "futurecad_index": index,
                "_reference_program": clean_code(prepared["output"]),
                "_unit_note": "numbers in the description/code are used literally as mm (source says 'units'/'mm')",
            }
        )
        kept.append(task)
        report.append({"index": index, "task_id": task_id, "status": "ok", "reason": None})
        print(f"[{index:02d}] kept {task_id} | constraints: {sorted(task['constraints'])}")

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        "\n".join(json.dumps(task, ensure_ascii=False, sort_keys=True) for task in kept) + "\n",
        encoding="utf-8",
    )
    report_path = Path(args.report)
    report_path.write_text(
        json.dumps(
            {
                "input": str(input_path),
                "records": len(records),
                "kept": len(kept),
                "rejected": len(records) - len(kept),
                "rejection_counts": dict(reasons),
                "per_record": report,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"\nrecords={len(records)} kept={len(kept)} rejected={len(records)-len(kept)} -> {out_path}")
    if reasons:
        print("rejections:", json.dumps(dict(reasons), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
