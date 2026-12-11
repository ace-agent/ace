"""Task filtering pipeline (gates G2-G4 from docs/DATA_PIPELINE.md).

G1 (executability) happens at import time. This script adds:

* **G2 text-constraint consistency** - the numbers in the instruction must be
  consistent with the geometry-derived constraints (bounding box, hole
  diameters). Text2CAD writes numbers as words ("zero point one one four
  nine"), so both digits and spelled-out numbers are parsed.
* **G3 de-duplication** - identical reference programs, or instructions whose
  token Jaccard similarity exceeds a threshold, are collapsed.
* **G4 solvability screening** - run the baseline B0 (no playbook, no
  reflection) N times per task; tasks the model never solves (noise/unsolvable)
  or always solves (saturated) carry no experimental signal and are removed.

Usage (PowerShell)::

    & C:\\ProgramData\\anaconda3\\envs\\cad_agent\\python.exe scripts\\filter_tasks.py `
        --input eval\\cad\\data\\external_t2cq_120.jsonl --out data\\curated --name external `
        --min-coverage 0.5 --attempts 2

Use ``--no-screen`` to run only the static gates (no API calls), and
``--dry-run`` to print the plan.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from eval.cad.playbook import jaccard, normalize_tokens  # noqa: E402

DEFAULT_TOLERANCE = 0.2
DEFAULT_DEDUP_JACCARD = 0.9
DEFAULT_MIN_COVERAGE = 0.5

_DIGIT_RE = re.compile(r"\d+(?:\.\d+)?")
_WORD_DIGITS = {
    "zero": 0,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
}


# ---------------------------------------------------------------------------
# number extraction (digits + Text2CAD spelled-out numbers)
# ---------------------------------------------------------------------------
def spelled_numbers(text: str) -> List[float]:
    """Parse runs like "zero point one one four nine" into 0.1149."""
    tokens = re.findall(r"[a-z]+", (text or "").lower())
    values: List[float] = []
    index = 0
    while index < len(tokens):
        if tokens[index] not in _WORD_DIGITS:
            index += 1
            continue

        digits: List[str] = []
        while index < len(tokens) and tokens[index] in _WORD_DIGITS:
            digits.append(str(_WORD_DIGITS[tokens[index]]))
            index += 1

        fraction = ""
        if index < len(tokens) and tokens[index] == "point":
            index += 1
            while index < len(tokens) and tokens[index] in _WORD_DIGITS:
                fraction += str(_WORD_DIGITS[tokens[index]])
                index += 1

        literal = "".join(digits) + (("." + fraction) if fraction else "")
        try:
            values.append(float(literal))
        except ValueError:  # pragma: no cover - defensive
            continue
    return values


def extract_numbers(text: str) -> List[float]:
    """All numeric values in ``text``: digits plus spelled-out numbers."""
    values = [float(match) for match in _DIGIT_RE.findall(text or "")]
    values.extend(spelled_numbers(text))
    return values


def derived_values(constraints: Dict[str, Any], max_holes: int = 4) -> List[float]:
    """Geometry values an instruction should mention: bbox sides + hole diameters."""
    values: List[float] = []
    bbox = constraints.get("bbox_size") or {}
    for axis in ("x", "y", "z"):
        if isinstance(bbox.get(axis), (int, float)):
            values.append(float(bbox[axis]))

    holes = constraints.get("holes") or {}
    groups = holes.get("groups") if isinstance(holes.get("groups"), list) else None
    diameters = [group.get("diameter") for group in groups] if groups else [holes.get("diameter")]
    for diameter in diameters:
        if isinstance(diameter, (int, float)):
            values.append(float(diameter))
    return values[: 3 + max_holes]


def consistency_coverage(
    instruction: str,
    constraints: Dict[str, Any],
    *,
    tolerance: float = DEFAULT_TOLERANCE,
) -> Dict[str, Any]:
    """Fraction of derived geometry values that appear in the instruction."""
    values = derived_values(constraints)
    numbers = extract_numbers(instruction)
    if not values or not numbers:
        return {"coverage": 0.0, "matched": 0, "total": len(values), "details": []}

    details = []
    matched = 0
    for value in values:
        best = min(
            (abs(number - value) / max(abs(value), 1e-12) for number in numbers),
            default=float("inf"),
        )
        hit = best <= tolerance
        matched += 1 if hit else 0
        details.append({"value": value, "best_relative_error": round(best, 4), "matched": hit})

    return {
        "coverage": matched / len(values),
        "matched": matched,
        "total": len(values),
        "details": details,
    }


# ---------------------------------------------------------------------------
# de-duplication
# ---------------------------------------------------------------------------
def deduplicate(
    tasks: Sequence[Dict[str, Any]],
    *,
    threshold: float = DEFAULT_DEDUP_JACCARD,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Drop tasks with an identical reference program or a near-identical instruction."""
    kept: List[Dict[str, Any]] = []
    dropped: List[Dict[str, Any]] = []
    seen_hashes: Dict[str, str] = {}
    seen_tokens: List[Tuple[str, set]] = []

    for task in tasks:
        reference_hash = (task.get("metadata") or {}).get("reference_program_sha256")
        if reference_hash and reference_hash in seen_hashes:
            dropped.append({"task_id": task["task_id"], "reason": "duplicate_program",
                            "duplicate_of": seen_hashes[reference_hash]})
            continue

        tokens = normalize_tokens(task.get("instruction", ""))
        duplicate_of = None
        for other_id, other_tokens in seen_tokens:
            if jaccard(tokens, other_tokens) >= threshold:
                duplicate_of = other_id
                break
        if duplicate_of:
            dropped.append({"task_id": task["task_id"], "reason": "duplicate_instruction",
                            "duplicate_of": duplicate_of})
            continue

        if reference_hash:
            seen_hashes[reference_hash] = task["task_id"]
        seen_tokens.append((task["task_id"], tokens))
        kept.append(task)

    return kept, dropped


# ---------------------------------------------------------------------------
# screening
# ---------------------------------------------------------------------------
def aggregate_screening(
    attempts: Sequence[Dict[str, Dict[str, Any]]],
) -> Dict[str, Dict[str, Any]]:
    """Merge per-attempt summaries into a pass rate per task.

    Each attempt is ``{task_id: {"passed": bool, "status": str}}``.
    """
    totals: Dict[str, Dict[str, Any]] = {}
    for attempt in attempts:
        for task_id, result in attempt.items():
            entry = totals.setdefault(
                task_id, {"attempts": 0, "passed": 0, "statuses": {}, "cap_hits": 0, "tokens": []}
            )
            entry["attempts"] += 1
            entry["passed"] += 1 if result.get("passed") else 0
            entry["cap_hits"] += 1 if result.get("hit_cap") else 0
            if result.get("completion_tokens") is not None:
                entry["tokens"].append(int(result["completion_tokens"]))
            status = result.get("status", "unknown")
            entry["statuses"][status] = entry["statuses"].get(status, 0) + 1

    for entry in totals.values():
        entry["pass_rate"] = entry["passed"] / entry["attempts"] if entry["attempts"] else 0.0
        tokens = sorted(entry.pop("tokens", []))
        entry["median_completion_tokens"] = tokens[len(tokens) // 2] if tokens else None
    return totals


def select_by_pass_rate(
    tasks: Sequence[Dict[str, Any]],
    pass_rates: Dict[str, Dict[str, Any]],
    *,
    keep_min: float = 0.0,
    keep_max: float = 0.99,
    max_cap_hits: int = 0,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Keep tasks whose B0 pass rate lies strictly inside (keep_min, keep_max).

    Tasks whose generation hit the ``max_tokens`` cap are dropped first: an empty
    response is a budget artifact, not evidence that the task is hard or
    unsolvable.
    """
    kept: List[Dict[str, Any]] = []
    dropped: List[Dict[str, Any]] = []
    for task in tasks:
        info = pass_rates.get(task["task_id"])
        if info is None:
            dropped.append({"task_id": task["task_id"], "reason": "not_screened"})
            continue
        if info.get("cap_hits", 0) > max_cap_hits:
            dropped.append(
                {
                    "task_id": task["task_id"],
                    "reason": "infeasible_budget",
                    "cap_hits": info["cap_hits"],
                    "attempts": info["attempts"],
                    "median_completion_tokens": info.get("median_completion_tokens"),
                }
            )
            continue
        rate = info["pass_rate"]
        if rate <= keep_min:
            dropped.append({"task_id": task["task_id"], "reason": "unsolvable", "pass_rate": rate})
        elif rate >= keep_max:
            dropped.append({"task_id": task["task_id"], "reason": "saturated", "pass_rate": rate})
        else:
            enriched = dict(task)
            enriched["metadata"] = dict(task.get("metadata") or {})
            enriched["metadata"]["b0_pass_rate"] = round(rate, 3)
            enriched["metadata"]["b0_attempts"] = info["attempts"]
            enriched["metadata"]["b0_median_completion_tokens"] = info.get("median_completion_tokens")
            kept.append(enriched)
    return kept, dropped


# ---------------------------------------------------------------------------
# I/O helpers
# ---------------------------------------------------------------------------
def load_tasks(path: Path) -> List[Dict[str, Any]]:
    rows = []
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


def write_tasks(path: Path, tasks: Sequence[Dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "\n".join(json.dumps(task, ensure_ascii=False, sort_keys=True) for task in tasks) + "\n",
        encoding="utf-8",
    )


def _token_usage_by_task(
    save_path: Path, ordered_task_ids: Sequence[str], max_tokens: int
) -> Dict[str, Dict[str, Any]]:
    """Map ``test_eval_<index>`` LLM logs back to task ids.

    ``evaluate_test_set`` enumerates samples in input order, so log index i
    corresponds to the i-th task of the screened file.
    """
    usage: Dict[str, Dict[str, Any]] = {}
    for path in save_path.rglob("detailed_llm_logs/*.json"):
        try:
            record = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        call_id = str(record.get("call_id") or "")
        match = re.match(r"test_eval_(\d+)$", call_id)
        if not match:
            continue
        index = int(match.group(1))
        if index >= len(ordered_task_ids):
            continue
        tokens = int(record.get("response_num_tokens") or 0)
        usage[ordered_task_ids[index]] = {
            "completion_tokens": tokens,
            "hit_cap": max_tokens > 0 and tokens >= max_tokens,
        }
    return usage


def run_screening_attempt(
    *,
    tasks_path: Path,
    ordered_task_ids: Sequence[str],
    save_path: Path,
    task_name: str,
    python: str,
    timeout: float,
    max_tokens: int = 32768,
) -> Dict[str, Dict[str, Any]]:
    """One B0 pass over all tasks; returns ``{task_id: {passed, status, tokens}}``."""
    config_path = save_path / "screen_config.json"
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(
        json.dumps({task_name: {"test_data": str(tasks_path)}}, indent=2), encoding="utf-8"
    )

    command = [
        python, "-m", "eval.cad.run",
        "--task_name", task_name,
        "--mode", "eval_only",
        "--data_config", str(config_path),
        "--playbook-mode", "none",
        "--no-reflection",
        "--test_workers", "2",
        "--max_tokens", str(max_tokens),
        "--save_path", str(save_path),
    ]
    completed = subprocess.run(
        command, cwd=str(REPO_ROOT), capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=timeout,
    )
    if completed.returncode != 0:
        print("\n".join((completed.stdout or "").splitlines()[-20:]))
        raise SystemExit(f"screening attempt failed ({save_path})")

    summary_path = save_path / "cad_execution_summary.json"
    if not summary_path.exists():
        raise SystemExit(f"screening produced no summary: {summary_path}")
    summary = json.loads(summary_path.read_text(encoding="utf-8-sig"))

    usage = _token_usage_by_task(save_path, ordered_task_ids, max_tokens)
    results: Dict[str, Dict[str, Any]] = {}
    for record in summary.get("executions") or []:
        passed = record.get("constraints_passed") is True and record.get("status") == "success"
        info = usage.get(record["task_id"], {})
        results[record["task_id"]] = {
            "passed": passed,
            "status": record.get("status"),
            "completion_tokens": info.get("completion_tokens"),
            "hit_cap": bool(info.get("hit_cap")),
        }
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="Filter CAD tasks (G2-G4)")
    parser.add_argument("--input", required=True)
    parser.add_argument("--out", default=str(REPO_ROOT / "data" / "curated"))
    parser.add_argument("--name", default="tasks")
    parser.add_argument("--min-coverage", type=float, default=DEFAULT_MIN_COVERAGE)
    parser.add_argument("--dedup-jaccard", type=float, default=DEFAULT_DEDUP_JACCARD)
    parser.add_argument("--attempts", type=int, default=2)
    parser.add_argument("--max-tokens", type=int, default=32768,
                        help="generation budget for screening; cap hits are treated as infeasible")
    parser.add_argument("--max-cap-hits", type=int, default=0,
                        help="allowed number of attempts that hit the token cap")
    parser.add_argument("--keep-min", type=float, default=0.0)
    parser.add_argument("--keep-max", type=float, default=0.99)
    parser.add_argument("--no-screen", action="store_true")
    parser.add_argument("--python", default=sys.executable)
    parser.add_argument("--screen-timeout", type=float, default=7200.0)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    input_path = Path(args.input)
    out_dir = Path(args.out)
    tasks = load_tasks(input_path)
    report: Dict[str, Any] = {"input": str(input_path), "total": len(tasks), "gates": {}}

    # -- G2: text / constraint consistency ---------------------------------
    consistent: List[Dict[str, Any]] = []
    inconsistent: List[Dict[str, Any]] = []
    for task in tasks:
        coverage = consistency_coverage(task.get("instruction", ""), task.get("constraints") or {})
        if coverage["coverage"] >= args.min_coverage:
            task.setdefault("metadata", {})["text_coverage"] = round(coverage["coverage"], 3)
            consistent.append(task)
        else:
            inconsistent.append(
                {
                    "task_id": task["task_id"],
                    "reason": "text_constraint_mismatch",
                    "coverage": round(coverage["coverage"], 3),
                    "details": coverage["details"],
                }
            )
    report["gates"]["G2_text_consistency"] = {
        "kept": len(consistent),
        "dropped": len(inconsistent),
        "dropped_detail": inconsistent[:20],
    }

    # -- G3: de-duplication -------------------------------------------------
    deduped, duplicates = deduplicate(consistent, threshold=args.dedup_jaccard)
    report["gates"]["G3_dedup"] = {
        "kept": len(deduped),
        "dropped": len(duplicates),
        "dropped_detail": duplicates[:20],
    }

    # -- G4: solvability screening -----------------------------------------
    if args.no_screen:
        curated = deduped
        report["gates"]["G4_screening"] = {"skipped": True}
    else:
        candidates_path = out_dir / f"{args.name}_candidates.jsonl"
        write_tasks(candidates_path, deduped)
        attempts = []
        for index in range(max(1, args.attempts)):
            screen_dir = out_dir / "screening" / f"{args.name}_r{index + 1}"
            if args.dry_run:
                print(f"[dry-run] attempt {index + 1}: {screen_dir}")
                continue
            print(f"\n=== screening attempt {index + 1}/{args.attempts} -> {screen_dir}")
            attempts.append(
                run_screening_attempt(
                    tasks_path=candidates_path.resolve(),
                    ordered_task_ids=[task["task_id"] for task in deduped],
                    save_path=screen_dir.resolve(),
                    task_name=args.name,
                    python=args.python,
                    timeout=args.screen_timeout,
                    max_tokens=args.max_tokens,
                )
            )
        if args.dry_run:
            report["gates"]["G4_screening"] = {"dry_run": True}
            curated = deduped
        else:
            pass_rates = aggregate_screening(attempts)
            curated, rejected = select_by_pass_rate(
                deduped,
                pass_rates,
                keep_min=args.keep_min,
                keep_max=args.keep_max,
                max_cap_hits=args.max_cap_hits,
            )
            distribution = sorted(round(info["pass_rate"], 3) for info in pass_rates.values())
            report["gates"]["G4_screening"] = {
                "attempts": len(attempts),
                "max_tokens": args.max_tokens,
                "screened": len(pass_rates),
                "kept": len(curated),
                "dropped": len(rejected),
                "cap_hit_tasks": sum(1 for info in pass_rates.values() if info.get("cap_hits", 0) > 0),
                "pass_rate_distribution": distribution,
                "dropped_detail": rejected[:40],
            }

    output_path = out_dir / f"{args.name}_curated.jsonl"
    write_tasks(output_path, curated)
    report["curated"] = {"path": str(output_path), "count": len(curated)}

    report_path = out_dir / f"{args.name}_filter_report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n=== filter summary ===")
    print(json.dumps({key: {k: v for k, v in value.items() if k != "dropped_detail"}
                      for key, value in report["gates"].items()}, ensure_ascii=False, indent=2))
    print(f"curated: {len(curated)} tasks -> {output_path}")
    print(f"report : {report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
