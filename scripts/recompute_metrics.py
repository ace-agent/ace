"""Recompute ``metrics.json`` for every (group, repeat) of an experiment dir.

Usage::

    & C:\\ProgramData\\anaconda3\\envs\\cad_agent\\python.exe scripts\\recompute_metrics.py `
        --dirs results\\clean_main results\\clean_ablations

Needed when the metric definition changes: the eval artifacts already contain
everything, so only the derived metrics have to be recomputed.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from eval.cad.metrics import aggregate_metrics, compute_metrics  # noqa: E402


def recompute(root: Path) -> List[dict]:
    records = []
    for group_dir in sorted(root.iterdir()):
        if not group_dir.is_dir() or group_dir.name.startswith("_"):
            continue
        for repeat_dir in sorted(group_dir.iterdir()):
            if not repeat_dir.is_dir() or not repeat_dir.name.startswith("r"):
                continue
            eval_dir = repeat_dir / "eval"
            if not (eval_dir / "cad_execution_summary.json").exists():
                continue
            metrics = compute_metrics(eval_dir)
            (repeat_dir / "metrics.json").write_text(
                json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            records.append(
                {"group": group_dir.name, "repeat": int(repeat_dir.name[1:]), "metrics": metrics}
            )
    return records


def main() -> int:
    parser = argparse.ArgumentParser(description="Recompute metrics.json from eval artifacts")
    parser.add_argument("--dirs", nargs="+", required=True)
    args = parser.parse_args()

    for target in args.dirs:
        root = Path(target)
        records = recompute(root)
        (root / "results.jsonl").write_text(
            "\n".join(json.dumps(r, ensure_ascii=False, sort_keys=True) for r in records) + "\n",
            encoding="utf-8",
        )
        summary = {"groups": {}, "markdown": ""}
        for group in sorted({r["group"] for r in records}):
            summary["groups"][group] = aggregate_metrics(
                [r["metrics"] for r in records if r["group"] == group]
            )
        (root / "summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        lines = []
        for group, agg in summary["groups"].items():
            lines.append(
                f"{group}: constraint {agg.get('constraint_satisfaction_rate_mean', 0):.3f} "
                f"exec_success {agg.get('program_execution_success_rate_mean', 0):.3f} "
                f"runs {agg.get('runs', 0)}"
            )
        print(f"[{root}]")
        print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
