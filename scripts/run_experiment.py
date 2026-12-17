"""Experiment matrix runner (Phase 7B): B0-B4 baselines + ablations.

Each (group, repeat) runs in its own directory:

    results/experiments/<group>/r<k>/adapt/   offline adaptation (B3/B4/A*)
    results/experiments/<group>/r<k>/eval/    eval_only on the test set
    results/experiments/<group>/r<k>/metrics.json

Groups are defined only by CLI switches on the single ``eval.cad.run`` entry
point, so "the only difference between groups" is auditable from
``run_config.json`` (the script re-checks this and records it in the summary).

Usage (PowerShell)::

    & C:\\ProgramData\\anaconda3\\envs\\cad_agent\\python.exe scripts\\run_experiment.py `
        --out results\\experiments --groups B0,B4 --repeats 1 --limit 10 --dry-run

Then without ``--dry-run`` for the real run. ``--resume`` skips repeats that
already have ``metrics.json``.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from eval.cad.metrics import aggregate_metrics, compute_metrics  # noqa: E402

GENERATED_CONFIG = REPO_ROOT / "data" / "curated" / "generated_config.json"
PROFILE_32K = REPO_ROOT / "configs" / "llm" / "deepseek_flash_high_32k.json"

#: Group -> generator of CLI switches. Everything else is held constant.
GROUPS: Dict[str, Dict[str, Any]] = {
    "B0": {"playbook_mode": "none", "feedback_mode": "evidence", "no_reflection": True},
    "B1": {"playbook_mode": "static", "feedback_mode": "evidence", "no_reflection": True},
    "B2": {"playbook_mode": "retrieved", "feedback_mode": "evidence", "no_reflection": True},
    "B3": {"playbook_mode": "evolved", "feedback_mode": "text", "no_reflection": False},
    "B4": {"playbook_mode": "evolved", "feedback_mode": "evidence", "no_reflection": False},
    "A2": {"playbook_mode": "evolved", "feedback_mode": "evidence", "no_reflection": False,
           "ablate_applicability": True},
    "A3": {"playbook_mode": "evolved", "feedback_mode": "evidence", "no_reflection": False,
           "ablate_curation_passes": True},
    "A4": {"playbook_mode": "evolved", "feedback_mode": "evidence", "no_reflection": False,
           "grading_mode": "execution"},
}

#: Groups that adapt on the training split first.
ADAPTING_GROUPS = {"B3", "B4", "A2", "A3", "A4"}


def group_switches(group: str) -> List[str]:
    """CLI switches for one group (raises for unknown names)."""
    if group not in GROUPS:
        raise KeyError(f"unknown group {group!r}; known: {sorted(GROUPS)}")
    spec = GROUPS[group]
    switches = [
        "--playbook-mode", spec["playbook_mode"],
        "--feedback-mode", spec["feedback_mode"],
        "--grading-mode", spec.get("grading_mode", "constraints"),
    ]
    if spec.get("no_reflection"):
        switches.append("--no-reflection")
    if spec.get("ablate_applicability"):
        switches.append("--ablate-applicability")
    if spec.get("ablate_curation_passes"):
        switches.append("--ablate-curation-passes")
    return switches


def write_adapt_config(source_config: Path, out_dir: Path, task_name: str) -> Path:
    """Train/val-only config so adaptation does not pay for internal tests."""
    config = json.loads(source_config.read_text(encoding="utf-8-sig"))
    key = next(iter(config))
    entry = config[key]
    adapt_entry = {"train_data": entry["train_data"], "val_data": entry["val_data"]}
    path = out_dir / "adapt_config.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({task_name: adapt_entry}, indent=2), encoding="utf-8")
    return path


def build_commands(
    *,
    group: str,
    repeat: int,
    out: Path,
    python: str,
    adapt_config: Path,
    test_config: Path,
    test_task_name: str,
    limit: Optional[int],
    max_tokens: int,
    playbook: Optional[Path],
) -> Dict[str, List[str]]:
    """Adapt / eval command lines for one (group, repeat)."""
    base = [python, "-m", "eval.cad.run"]
    common = ["--test_workers", "2", "--max_tokens", str(max_tokens)]
    if limit:
        common += ["--limit", str(limit)]

    commands: Dict[str, List[str]] = {}

    if group in ADAPTING_GROUPS:
        commands["adapt"] = base + [
            "--task_name", "generated",
            "--mode", "offline",
            "--data_config", str(adapt_config),
            "--save_path", str(out / group / f"r{repeat}" / "adapt"),
            "--max_num_rounds", "1",
            "--curator_frequency", "1",
            "--eval_steps", "1000",
        ] + common + group_switches(group)

    evaluate = base + [
        "--task_name", test_task_name,
        "--mode", "eval_only",
        "--data_config", str(test_config),
        "--save_path", str(out / group / f"r{repeat}" / "eval"),
    ] + common + group_switches(group)

    if playbook is not None:
        evaluate += ["--initial_playbook_path", str(playbook)]
    commands["eval"] = evaluate
    return commands


def find_playbook(adapt_dir: Path) -> Optional[Path]:
    runs = sorted(path for path in adapt_dir.glob("ace_run_*") if path.is_dir())
    for run in reversed(runs):
        for name in ("final_playbook.txt", "best_playbook.txt"):
            candidate = run / name
            if candidate.exists():
                return candidate
    return None


def run_phase(name: str, command: List[str], dry_run: bool) -> None:
    print(f"\n=== [{name}] " + " ".join(command))
    if dry_run:
        return
    completed = subprocess.run(
        command, cwd=str(REPO_ROOT), capture_output=True, text=True,
        encoding="utf-8", errors="replace",
    )
    if completed.returncode != 0:
        print("\n".join((completed.stdout or "").splitlines()[-15:]))
        print((completed.stderr or "")[-1500:])
        raise SystemExit(f"phase {name} failed")
    tail = "\n".join((completed.stdout or "").splitlines()[-6:])
    print(tail)


def summarize(results: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """Aggregate per-group metrics and build a markdown table."""
    by_group: Dict[str, List[Dict[str, Any]]] = {}
    for record in results:
        by_group.setdefault(record["group"], []).append(record["metrics"])

    summary: Dict[str, Any] = {"groups": {}, "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    lines = [
        "# Experiment results",
        "",
        "| group | repeats | constraint satisfaction | execution success | valid shape | "
        "non-parametric | LLM calls | prompt tok | completion tok |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for group in sorted(by_group):
        aggregated = aggregate_metrics(by_group[group])
        summary["groups"][group] = aggregated

        def _rate(key: str) -> str:
            mean = aggregated.get(f"{key}_mean", 0.0)
            std = aggregated.get(f"{key}_std", 0.0)
            return f"{mean:.3f} ± {std:.3f}"

        lines.append(
            f"| {group} | {aggregated['runs']} | {_rate('constraint_satisfaction_rate')} | "
            f"{_rate('program_execution_success_rate')} | {_rate('valid_shape_rate')} | "
            f"{_rate('non_parametric_entry_rate')} | {aggregated['llm_calls']} | "
            f"{aggregated['prompt_tokens']} | {aggregated['completion_tokens']} |"
        )
    summary["markdown"] = "\n".join(lines) + "\n"
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the B0-B4 experiment matrix")
    parser.add_argument("--out", default=str(REPO_ROOT / "results" / "experiments"))
    parser.add_argument("--groups", default="B0,B1,B2,B3,B4")
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--limit", type=int, default=None, help="number of test tasks")
    parser.add_argument("--test-config", default=None,
                        help="data config with the test split (defaults to generated_config)")
    parser.add_argument("--adapt-config", default=None,
                        help="data config used for adaptation (defaults to generated_config)")
    parser.add_argument("--test-task-name", default=None)
    parser.add_argument("--max-tokens", type=int, default=32768)
    parser.add_argument("--python", default=sys.executable)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--initial-playbook", default=None,
                        help="playbook snapshot used to warm-start adaptation (text file); "
                             "its sibling playbook_meta.jsonl / playbook_audit.jsonl are copied "
                             "into <out>/<group>/r<k>/adapt before the run")
    args = parser.parse_args()

    groups = [group.strip() for group in args.groups.split(",") if group.strip()]
    for group in groups:
        group_switches(group)  # validate early

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    test_config = Path(args.test_config) if args.test_config else GENERATED_CONFIG
    adapt_source = Path(args.adapt_config) if args.adapt_config else GENERATED_CONFIG
    test_task_name = args.test_task_name or next(iter(json.loads(test_config.read_text(encoding="utf-8-sig"))))
    adapt_config = write_adapt_config(adapt_source, out / "_config", "generated")

    results: List[Dict[str, Any]] = []
    for group in groups:
        for repeat in range(1, args.repeats + 1):
            repeat_dir = out / group / f"r{repeat}"
            metrics_path = repeat_dir / "metrics.json"
            if args.resume and metrics_path.exists():
                results.append({"group": group, "repeat": repeat,
                                "metrics": json.loads(metrics_path.read_text(encoding="utf-8"))})
                print(f"skip {group} r{repeat} (metrics exist)")
                continue

            playbook = None
            commands = build_commands(
                group=group, repeat=repeat, out=out, python=args.python,
                adapt_config=adapt_config, test_config=test_config,
                test_task_name=test_task_name, limit=args.limit,
                max_tokens=args.max_tokens, playbook=None,
            )
            if "adapt" in commands:
                if args.initial_playbook:
                    seed = Path(args.initial_playbook)
                    if not seed.exists():
                        raise SystemExit(f"initial playbook not found: {seed}")
                    adapt_dir = repeat_dir / "adapt"
                    adapt_dir.mkdir(parents=True, exist_ok=True)
                    # Continue the previous curator state: copy the sidecar meta/audit
                    # that belongs to the snapshot (only if not already present, so a
                    # re-run never clobbers state from an earlier partial attempt).
                    for sidecar in ("playbook_meta.jsonl", "playbook_audit.jsonl"):
                        source = seed.parent / sidecar
                        target = adapt_dir / sidecar
                        if source.exists() and not target.exists():
                            shutil.copyfile(source, target)
                    commands["adapt"] = commands["adapt"] + [
                        "--initial_playbook_path", str(seed),
                    ]
                run_phase(f"{group} r{repeat} adapt", commands["adapt"], args.dry_run)
                if not args.dry_run:
                    playbook = find_playbook(repeat_dir / "adapt")
                    if playbook is None:
                        raise SystemExit(f"{group} r{repeat}: adaptation produced no playbook")
                    commands = build_commands(
                        group=group, repeat=repeat, out=out, python=args.python,
                        adapt_config=adapt_config, test_config=test_config,
                        test_task_name=test_task_name, limit=args.limit,
                        max_tokens=args.max_tokens, playbook=playbook,
                    )

            run_phase(f"{group} r{repeat} eval", commands["eval"], args.dry_run)
            if args.dry_run:
                continue

            metrics = compute_metrics(repeat_dir / "eval")
            repeat_dir.mkdir(parents=True, exist_ok=True)
            metrics_path.write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")
            results.append({"group": group, "repeat": repeat, "metrics": metrics})

    (out / "results.jsonl").write_text(
        "\n".join(json.dumps(record, ensure_ascii=False, sort_keys=True) for record in results) + "\n",
        encoding="utf-8",
    )

    summary = summarize(results)
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "RESULTS.md").write_text(summary["markdown"], encoding="utf-8")

    print("\n" + summary["markdown"])
    print(f"summary: {out / 'summary.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
