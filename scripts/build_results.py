"""Build ``RESULTS.md`` from an experiment directory (no hand-written numbers).

Usage::

    & C:\\ProgramData\\anaconda3\\envs\\cad_agent\\python.exe scripts\\build_results.py `
        --out results\\experiment_v2 --title "Pre-experiment v2"

Reads ``<out>/results.jsonl`` (written by ``run_experiment.py``) and each
``<group>/r<k>/eval/cad_execution_summary.json`` to produce:

* a group table with mean +/- std over repeats,
* a per-task outcome matrix,
* a per-family breakdown when the test tasks carry ``metadata.family``.
"""

from __future__ import annotations

import argparse
import json
import math
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

REPO_ROOT = Path(__file__).resolve().parents[1]


def load_json(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return default


def load_outcomes(run_dir: Path) -> Dict[str, bool]:
    summary = load_json(run_dir / "cad_execution_summary.json", {}) or {}
    outcomes: Dict[str, bool] = {}
    for record in summary.get("executions") or []:
        outcomes[record["task_id"]] = (
            record.get("constraints_passed") is True and record.get("status") == "success"
        )
    return outcomes


def sign_test(up: int, down: int) -> float:
    n = up + down
    if n == 0:
        return 1.0
    return sum(math.comb(n, k) for k in range(up, n + 1)) / (2 ** n)


def resolve_task_metadata(test_config: Optional[Path]) -> Dict[str, Dict[str, Any]]:
    if not test_config:
        return {}
    config = load_json(test_config, {}) or {}
    entry = next(iter(config.values()), {})
    path = Path(entry.get("test_data", ""))
    if not path.is_absolute():
        path = REPO_ROOT / path
    metadata: Dict[str, Dict[str, Any]] = {}
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line:
            continue
        task = json.loads(line)
        metadata[task["task_id"]] = task.get("metadata") or {}
    return metadata


def build(
    out: Path,
    *,
    title: str,
    test_config: Optional[Path] = None,
) -> str:
    results_path = out / "results.jsonl"
    records: List[Dict[str, Any]] = []
    if results_path.exists():
        for line in results_path.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if line:
                records.append(json.loads(line))
    if not records:
        raise SystemExit(f"no results in {results_path}")

    groups = sorted({record["group"] for record in records})
    repeats = sorted({record["repeat"] for record in records})

    # outcome matrices per group
    outcomes: Dict[str, Dict[int, Dict[str, bool]]] = defaultdict(dict)
    for record in records:
        group, repeat = record["group"], record["repeat"]
        outcomes[group][repeat] = load_outcomes(
            out / group / f"r{repeat}" / "eval"
        )

    task_ids = sorted({task for group in outcomes for run in outcomes[group].values() for task in run})
    metadata = resolve_task_metadata(test_config)

    lines: List[str] = [f"# {title}", ""]
    per_group = ", ".join(
        f"{g} x{len({record['repeat'] for record in records if record['group'] == g})}"
        for g in groups
    )
    lines.append(
        f"Groups: {', '.join(groups)} | repeats per group: {per_group} | tasks: {len(task_ids)}"
    )
    lines.append("")
    lines.append(
        "| group | constraint satisfaction | execution success | valid shape | "
        "playbook entries | LLM calls | prompt tok | completion tok |"
    )
    lines.append("|---|---|---|---|---|---|---|---|")

    for group in groups:
        metrics = [record["metrics"] for record in records if record["group"] == group]
        def stat(key: str) -> Tuple[float, float]:
            values = [float(m.get(key) or 0.0) for m in metrics]
            mean = sum(values) / len(values)
            if len(values) < 2:
                return mean, 0.0
            var = sum((v - mean) ** 2 for v in values) / (len(values) - 1)
            return mean, var ** 0.5
        cs, cs_std = stat("constraint_satisfaction_rate")
        es, es_std = stat("program_execution_success_rate")
        vs, vs_std = stat("valid_shape_rate")
        entries = int(sum(float(m.get("playbook_entries") or 0) for m in metrics) / len(metrics))
        calls = sum(int(m.get("llm_calls") or 0) for m in metrics)
        prompt = sum(int(m.get("prompt_tokens") or 0) for m in metrics)
        completion = sum(int(m.get("completion_tokens") or 0) for m in metrics)
        lines.append(
            f"| {group} | {cs:.3f} ± {cs_std:.3f} | {es:.3f} ± {es_std:.3f} | "
            f"{vs:.3f} ± {vs_std:.3f} | {entries} | {calls} | {prompt} | {completion} |"
        )

    lines += ["", "## Per-task outcomes", "", "| task | family | " + " | ".join(groups) + " |"]
    lines.append("|---" * (len(groups) + 2) + "|")
    for task_id in task_ids:
        family = (metadata.get(task_id) or {}).get("family", "?")
        cells = []
        for group in groups:
            marks = "".join(
                "P" if outcomes[group].get(rep, {}).get(task_id) else "."
                for rep in repeats
            )
            cells.append(marks)
        lines.append(f"| {task_id} | {family} | " + " | ".join(cells) + " |")
    lines.append("")
    lines.append("`P` = constraint-satisfaction pass; one column per repeat.")

    # per-family summary (each group uses its own repeats)
    group_repeats = {
        group: sorted(reps) for group, reps in
        ((g, {record["repeat"] for record in records if record["group"] == g}) for g in groups)
    }
    families = sorted({(metadata.get(t) or {}).get("family") for t in task_ids} - {None})
    if families:
        lines += ["", "## Per-family pass rate (pooled over the group's repeats)", "",
                  "| family | " + " | ".join(groups) + " |", "|---" * (len(groups) + 1) + "|"]
        for family in families:
            fam_tasks = [t for t in task_ids if (metadata.get(t) or {}).get("family") == family]
            cells = []
            for group in groups:
                reps = group_repeats[group]
                ok = sum(
                    1 for rep in reps for t in fam_tasks if outcomes[group].get(rep, {}).get(t)
                )
                cells.append(f"{ok}/{len(fam_tasks) * len(reps)}")
            lines.append(f"| {family} | " + " | ".join(cells) + " |")

    # pairwise sign tests over task x repeat observations
    lines += ["", "## Pairwise comparisons (task x repeat observations)", "",
              "| comparison | fixed | broken | one-sided sign-test p |", "|---|---|---|---|"]
    for i, first in enumerate(groups):
        for second in groups[i + 1:]:
            up = down = 0
            for rep in repeats:
                for task_id in task_ids:
                    a = outcomes[first].get(rep, {}).get(task_id)
                    b = outcomes[second].get(rep, {}).get(task_id)
                    if a is not None and b is not None:
                        up += 1 if (not a and b) else 0
                        down += 1 if (a and not b) else 0
            lines.append(f"| {first} → {second} | {up} | {down} | {sign_test(up, down):.5f} |")

    lines += ["", "> Observations are task × repeat and therefore not independent; "
                  "treat the p-values as descriptive, not confirmatory.", ""]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Build RESULTS.md from an experiment dir")
    parser.add_argument("--out", required=True)
    parser.add_argument("--title", default="Experiment results")
    parser.add_argument("--test-config", default=None,
                        help="data config with the test split (for family metadata)")
    parser.add_argument("--write", default=None,
                        help="output markdown path (defaults to <out>/RESULTS.md)")
    args = parser.parse_args()

    out = Path(args.out)
    markdown = build(
        out,
        title=args.title,
        test_config=Path(args.test_config) if args.test_config else None,
    )
    target = Path(args.write) if args.write else out / "RESULTS.md"
    target.write_text(markdown, encoding="utf-8")
    print(markdown)
    print(f"\nwritten to {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
