"""Closed-loop demo: adapt on training tasks, then compare test tasks before/after.

Phase 6 deliverable (docs/PHASE6_PLAN.md §2). Steps:

1. ``adapt``   - offline adaptation starting from the empty CAD template
2. ``v0``      - evaluate the test tasks with the *empty* playbook
3. ``v1``      - evaluate the same test tasks with the adapted playbook
4. write ``demo_report.json`` + ``playbook_diff.md`` (+ per-phase ``metrics.json``)

Each phase runs in its own directory, so the CAD execution cache cannot leak
between "before" and "after" runs (that is the main way such a comparison can be
faked by accident).

Usage (PowerShell, from the repository root)::

    & C:\\ProgramData\\anaconda3\\envs\\cad_agent\\python.exe scripts\\demo_closed_loop.py `
        --out results\\demo_closed_loop --limit-train 4 --limit-test 2

Use ``--dry-run`` to print the commands without calling the API.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from eval.cad.metrics import compute_metrics  # noqa: E402

TEMPLATE_PLAYBOOK = REPO_ROOT / "configs" / "playbooks" / "cad_seed_initial.txt"
DATA_CONFIG = REPO_ROOT / "eval" / "cad" / "data" / "cad_config.json"
ADAPT_TASK_NAME = "cad_demo"


# ---------------------------------------------------------------------------
# helpers (pure, unit-tested)
# ---------------------------------------------------------------------------
def build_phase_commands(
    *,
    python: str,
    data_config: Path,
    out: Path,
    limit_train: int,
    limit_test: int,
    max_num_rounds: int,
    adapt_task_name: str = ADAPT_TASK_NAME,
    eval_task_name: str = "cad_seed",
) -> Dict[str, List[str]]:
    """Return the three ``eval.cad.run`` command lines for the demo.

    ``adapt`` uses ``data_config`` (train/val only, so no paid internal tests);
    both evaluations use the full dataset config because ``eval_only`` needs a
    test split. The task keys differ because the two configs define different
    dataset names.
    """
    base = [python, "-m", "eval.cad.run"]
    adapt = base + [
        "--task_name", adapt_task_name,
        "--mode", "offline",
        "--data_config", str(data_config),
        "--save_path", str(out / "adapt"),
        "--limit", str(limit_train),
        "--max_num_rounds", str(max_num_rounds),
        "--curator_frequency", "1",
        "--eval_steps", "1000",
        "--test_workers", "2",
        "--playbook-mode", "evolved",
    ]
    evaluate_v0 = base + [
        "--task_name", eval_task_name,
        "--mode", "eval_only",
        "--data_config", str(DATA_CONFIG),
        "--save_path", str(out / "test_v0"),
        "--limit", str(limit_test),
        "--test_workers", "2",
        "--playbook-mode", "evolved",
        "--initial_playbook_path", str(TEMPLATE_PLAYBOOK),
    ]
    evaluate_v1 = base + [
        "--task_name", eval_task_name,
        "--mode", "eval_only",
        "--data_config", str(DATA_CONFIG),
        "--save_path", str(out / "test_v1"),
        "--limit", str(limit_test),
        "--test_workers", "2",
        "--playbook-mode", "evolved",
        "--initial_playbook_path", "<V1_PLAYBOOK>",  # filled in after adaptation
    ]
    return {"adapt": adapt, "v0": evaluate_v0, "v1": evaluate_v1}


def write_adapt_config(out: Path, task_name: str = ADAPT_TASK_NAME) -> Path:
    """Train/val-only config: avoids paying for the internal initial/final tests."""
    config = {
        task_name: {
            "train_data": "eval/cad/data/cad_seed_train.jsonl",
            "val_data": "eval/cad/data/cad_seed_val.jsonl",
        }
    }
    path = out / "cad_demo_config.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(config, indent=2), encoding="utf-8")
    return path


def latest_run_dir(phase_dir: Path) -> Optional[Path]:
    """Newest ``ace_run_*`` directory produced by a phase."""
    if not phase_dir.exists():
        return None
    runs = sorted(path for path in phase_dir.glob("ace_run_*") if path.is_dir())
    return runs[-1] if runs else None


def find_playbook(phase_dir: Path) -> Optional[Path]:
    """Playbook written by a phase (final first, then best)."""
    run_dir = latest_run_dir(phase_dir)
    if run_dir is None:
        return None
    for name in ("final_playbook.txt", "best_playbook.txt"):
        candidate = run_dir / name
        if candidate.exists():
            return candidate
    return None


def load_meta(meta_path: Path) -> Dict[str, Dict[str, Any]]:
    if not meta_path.exists():
        return {}
    records: Dict[str, Dict[str, Any]] = {}
    for line in meta_path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if record.get("id"):
            records[record["id"]] = record
    return records


def build_playbook_diff(
    v0_text: str,
    v1_text: str,
    meta: Dict[str, Dict[str, Any]],
) -> str:
    """Markdown diff: bullets added between v0 and v1, with sidecar metadata."""
    from eval.cad.playbook import parse_entries, remove_entries

    v0_entries = parse_entries(v0_text)
    v1_entries = parse_entries(v1_text)
    v0_ids = {entry["id"] for entry in v0_entries}
    added = [entry for entry in v1_entries if entry["id"] not in v0_ids]
    removed_ids = [entry["id"] for entry in v0_entries if entry["id"] not in {e["id"] for e in v1_entries}]

    lines = ["# Playbook diff (v0 -> v1)", ""]
    lines.append(f"- v0 entries: **{len(v0_entries)}**")
    lines.append(f"- v1 entries: **{len(v1_entries)}**")
    lines.append(f"- added: **{len(added)}** | removed: **{len(removed_ids)}**")
    lines.append("")

    if removed_ids:
        lines.append("## Removed")
        for bullet_id in removed_ids:
            lines.append(f"- `{bullet_id}`")
        lines.append("")

    lines.append("## Added")
    for entry in added:
        record = meta.get(entry["id"], {})
        lines.append(f"### `{entry['id']}` - {entry['section']}")
        lines.append("")
        lines.append(entry["content"])
        lines.append("")
        lines.append(
            f"- type: `{record.get('type', 'untracked')}` | "
            f"status: `{record.get('status', 'untracked')}` | "
            f"confidence: {record.get('confidence', 'n/a')} | "
            f"parametric: {record.get('parametric', 'n/a')}"
        )
        applicability = record.get("applicability") or {}
        if applicability:
            lines.append(f"- applicability: `{json.dumps(applicability, ensure_ascii=False)}`")
        evidence = record.get("evidence") or {}
        if evidence:
            lines.append(f"- evidence: `{json.dumps(evidence, ensure_ascii=False)}`")
        lines.append("")

    if not added:
        lines.append("_No new bullets: the Curator added nothing in this adaptation run._")

    if v0_text.strip() == v1_text.strip():
        lines.append("")
        lines.append("> NOTE: v0 and v1 playbooks are byte-identical.")
    else:
        # sanity: nothing should have been silently dropped by the demo itself
        _, still_present = remove_entries(v1_text, v0_ids)
        if still_present:
            lines.append("")
            lines.append(f"> WARNING: {len(still_present)} v0 bullet(s) are missing from v1.")
    return "\n".join(lines)


def _delta(v0: Dict[str, Any], v1: Dict[str, Any]) -> Dict[str, Any]:
    keys = (
        "constraint_satisfaction_rate",
        "program_execution_success_rate",
        "valid_shape_rate",
        "non_parametric_entry_rate",
        "evidence_coverage_rate",
        "playbook_entries",
    )
    return {key: round(float(v1.get(key) or 0.0) - float(v0.get(key) or 0.0), 4) for key in keys}


# ---------------------------------------------------------------------------
# runner
# ---------------------------------------------------------------------------
def _run_phase(name: str, command: List[str], dry_run: bool) -> None:
    printable = " ".join(command)
    print(f"\n=== [{name}] {printable}")
    if dry_run:
        return
    completed = subprocess.run(
        command, cwd=str(REPO_ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace"
    )
    tail = "\n".join((completed.stdout or "").splitlines()[-15:])
    if completed.returncode != 0:
        print(tail)
        print((completed.stderr or "")[-2000:])
        raise SystemExit(f"phase '{name}' failed with exit code {completed.returncode}")
    print(tail)


def main() -> int:
    parser = argparse.ArgumentParser(description="ACE4CAD closed-loop demo")
    parser.add_argument("--out", default=str(REPO_ROOT / "results" / "demo_closed_loop"))
    parser.add_argument("--limit-train", type=int, default=4)
    parser.add_argument("--limit-test", type=int, default=2)
    parser.add_argument("--max-num-rounds", type=int, default=1)
    parser.add_argument("--python", default=sys.executable)
    parser.add_argument("--skip-adapt", action="store_true",
                        help="Reuse an existing adapt/ playbook instead of re-running adaptation")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    adapt_config = write_adapt_config(out)

    commands = build_phase_commands(
        python=args.python,
        data_config=adapt_config,
        out=out,
        limit_train=args.limit_train,
        limit_test=args.limit_test,
        max_num_rounds=args.max_num_rounds,
    )
    if args.skip_adapt and find_playbook(out / "adapt") is not None:
        print("\n=== [adapt] skipped (--skip-adapt): reusing existing playbook")
    else:
        _run_phase("adapt", commands["adapt"], args.dry_run)

    v1_playbook = find_playbook(out / "adapt")
    if args.dry_run:
        _run_phase("test_v0", commands["v0"], True)
        _run_phase("test_v1", commands["v1"], True)
        print("\n(dry run: no API calls made)")
        return 0

    if v1_playbook is None:
        raise SystemExit("adaptation produced no playbook file")

    commands["v1"] = [str(v1_playbook) if token == "<V1_PLAYBOOK>" else token for token in commands["v1"]]
    _run_phase("test_v0", commands["v0"], False)
    _run_phase("test_v1", commands["v1"], False)

    metrics = {
        "adapt": compute_metrics(out / "adapt"),
        "v0": compute_metrics(out / "test_v0"),
        "v1": compute_metrics(out / "test_v1"),
    }
    for name, payload in metrics.items():
        (out / f"metrics_{name}.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    v0_text = TEMPLATE_PLAYBOOK.read_text(encoding="utf-8-sig")
    v1_text = Path(v1_playbook).read_text(encoding="utf-8-sig")
    meta = load_meta(out / "adapt" / "playbook_meta.jsonl")
    diff = build_playbook_diff(v0_text, v1_text, meta)
    (out / "playbook_diff.md").write_text(diff, encoding="utf-8")

    # The eval phases start from a fresh sidecar, so their own quality report
    # cannot see the adapted metadata. Recompute it from the adaptation sidecar.
    from eval.cad.playbook import PlaybookStore

    adapted_quality = PlaybookStore(meta_path=out / "adapt" / "playbook_meta.jsonl").quality_report(
        v1_text
    )
    metrics["v1"].update(
        {
            "playbook_entries": adapted_quality["entries_total"],
            "non_parametric_entry_rate": adapted_quality["non_parametric_rate"],
            "evidence_coverage_rate": adapted_quality["evidence_coverage_rate"],
            "playbook_status": adapted_quality["by_status"],
        }
    )

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "args": vars(args),
        "playbook": {
            "v1_path": str(v1_playbook),
            "added": len(parse_added_ids(v0_text, v1_text)),
            "meta_entries": len(meta),
        },
        "metrics": metrics,
        "delta_v1_minus_v0": _delta(metrics["v0"], metrics["v1"]),
    }
    report_path = out / "demo_report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n" + "=" * 60)
    print(f"v0 constraint satisfaction: {metrics['v0']['constraint_satisfaction_rate']:.3f}")
    print(f"v1 constraint satisfaction: {metrics['v1']['constraint_satisfaction_rate']:.3f}")
    print(f"playbook bullets added    : {report['playbook']['added']}")
    print(f"report: {report_path}")
    print(f"diff  : {out / 'playbook_diff.md'}")
    return 0


def parse_added_ids(v0_text: str, v1_text: str) -> List[str]:
    from eval.cad.playbook import parse_entries

    v0_ids = {entry["id"] for entry in parse_entries(v0_text)}
    return [entry["id"] for entry in parse_entries(v1_text) if entry["id"] not in v0_ids]


if __name__ == "__main__":
    raise SystemExit(main())
