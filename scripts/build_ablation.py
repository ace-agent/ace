"""Build the ablation table (B0/B3/B4 + A2/A3) from two experiment directories.

Usage::

    & C:\\ProgramData\\anaconda3\\envs\\cad_agent\\python.exe scripts\\build_ablation.py `
        --main results\\experiment_v3 --ablations results\\ablations_v3 `
        --test-config data\\curated\\hard30_config.json --write docs\\RESULTS_ABLATION.md
"""

from __future__ import annotations

import argparse
import json
import math
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

REPO_ROOT = Path(__file__).resolve().parents[1]

DESCRIPTIONS = {
    "B0": "no memory",
    "B3": "text-only reflection",
    "B4": "full method (evidence + CAD playbook + curation)",
    "A2": "B4 without applicability metadata",
    "A3": "B4 without dedup/promotion/retirement/pruning",
}
ORDER = ("B0", "B3", "B4", "A2", "A3")


def load_json(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return default


def load_outcomes(run_dir: Path) -> Dict[str, bool]:
    summary = load_json(run_dir / "cad_execution_summary.json", {}) or {}
    return {
        record["task_id"]: (
            record.get("constraints_passed") is True and record.get("status") == "success"
        )
        for record in summary.get("executions") or []
    }


def collect(root: Path) -> Tuple[Dict[str, List[Dict[str, bool]]], List[str]]:
    runs: Dict[str, List[Dict[str, bool]]] = defaultdict(list)
    for group_dir in sorted(root.iterdir()):
        if not group_dir.is_dir() or group_dir.name.startswith("_"):
            continue
        for repeat_dir in sorted(group_dir.iterdir()):
            if not repeat_dir.is_dir() or not repeat_dir.name.startswith("r"):
                continue
            outcomes = load_outcomes(repeat_dir / "eval")
            if outcomes:
                runs[group_dir.name].append(outcomes)
    task_ids = sorted({task for runs_ in runs.values() for run in runs_ for task in run})
    return runs, task_ids


def load_families(test_config: Optional[Path]) -> Dict[str, str]:
    if not test_config:
        return {}
    config = load_json(test_config, {}) or {}
    entry = next(iter(config.values()), {})
    path = Path(entry.get("test_data", ""))
    if not path.is_absolute():
        path = REPO_ROOT / path
    families: Dict[str, str] = {}
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if line:
            task = json.loads(line)
            families[task["task_id"]] = (task.get("metadata") or {}).get("family", "?")
    return families


def sign_test(up: int, down: int) -> float:
    n = up + down
    if n == 0:
        return 1.0
    return sum(math.comb(n, k) for k in range(up, n + 1)) / (2 ** n)


def build(main: Path, ablations: Path, test_config: Optional[Path]) -> str:
    runs: Dict[str, List[Dict[str, bool]]] = {}
    for root in (main, ablations):
        part, _ = collect(root)
        for group, items in part.items():
            runs.setdefault(group, []).extend(items)

    task_ids = sorted({task for items in runs.values() for run in items for task in run})
    families = load_families(test_config)

    def rate(group: str) -> float:
        items = runs.get(group, [])
        if not items:
            return 0.0
        return sum(1 for run in items for t in task_ids if run.get(t)) / (len(items) * len(task_ids))

    lines = [
        "# Ablations on the 28-task calibrated set (16k budget)",
        "",
        "| group | description | repeats | constraint satisfaction | hard_housing | hard_plate |",
        "|---|---|---|---|---|---|",
    ]
    for group in ORDER:
        if group not in runs:
            continue
        items = runs[group]
        cells = []
        for family in ("hard_housing", "hard_plate"):
            fam_ids = [t for t in task_ids if families.get(t) == family]
            ok = sum(1 for run in items for t in fam_ids if run.get(t))
            cells.append(f"{ok}/{len(items) * len(fam_ids)}")
        lines.append(
            f"| {group} | {DESCRIPTIONS[group]} | {len(items)} | {rate(group):.3f} | "
            f"{cells[0]} | {cells[1]} |"
        )

    lines += ["", "## Pairwise comparisons", "",
              "| comparison | fixed | broken | one-sided sign-test p |", "|---|---|---|---|"]
    pairs = [("B4", "A2"), ("B4", "A3"), ("A2", "A3"), ("B4", "B3"), ("B4", "B0")]
    for better, worse in pairs:
        if better not in runs or worse not in runs:
            continue
        count = min(len(runs[better]), len(runs[worse]))
        up = down = 0
        for index in range(count):
            a, b = runs[worse][index], runs[better][index]
            for task in task_ids:
                if a.get(task) is False and b.get(task) is True:
                    up += 1
                elif a.get(task) is True and b.get(task) is False:
                    down += 1
        note = " (favours " + better + ")"
        lines.append(f"| {better} vs {worse}{note} | {up} | {down} | {sign_test(up, down):.4f} |")

    lines += ["", "Observations are task x repeat and therefore not independent; "
                  "p-values are descriptive.", ""]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Build the ablation table")
    parser.add_argument("--main", required=True)
    parser.add_argument("--ablations", required=True)
    parser.add_argument("--test-config", default=None)
    parser.add_argument("--write", default=None)
    args = parser.parse_args()

    markdown = build(
        Path(args.main),
        Path(args.ablations),
        Path(args.test_config) if args.test_config else None,
    )
    target = Path(args.write) if args.write else Path(args.main) / "RESULTS_ABLATION.md"
    target.write_text(markdown, encoding="utf-8")
    print(markdown)
    print(f"\nwritten to {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
