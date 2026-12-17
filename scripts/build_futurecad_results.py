"""Build docs/RESULTS_FUTURECAD.md from the warm-start FutureCAD run.

Reads:
    results/futurecad_b4/B4/r{1,2}/metrics.json
    results/futurecad_b4/B4/r{1,2}/eval/cad_execution_summary.json
    results/futurecad_b4/B4/r{1,2}/adapt/cad_execution_summary.json
    data/curated/futurecad_split_manifest.json

Writes:
    docs/RESULTS_FUTURECAD.md

Only descriptive numbers are produced (warm-start B4, no control groups).
"""

from __future__ import annotations

import json
import re
import statistics
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List

REPO_ROOT = Path(__file__).resolve().parents[1]
OUT_ROOT = REPO_ROOT / "results" / "futurecad_b4"
MANIFEST = REPO_ROOT / "data" / "curated" / "futurecad_split_manifest.json"
OUT_DOC = REPO_ROOT / "docs" / "RESULTS_FUTURECAD.md"
OUT32 = REPO_ROOT / "results" / "futurecad_b4_32k" / "B4" / "r1" / "eval"
METRICS32 = OUT32.parent / "metrics.json"
REPEATS = (1, 2)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def ids_of(text: str) -> List[str]:
    return re.findall(r"^\[([a-z]+-\d+)\]", text, flags=re.M)


def pct(value: float) -> str:
    return f"{value:.3f}"


def std(values: List[float]) -> float:
    return statistics.stdev(values) if len(values) > 1 else 0.0


def main() -> int:
    manifest = read_json(MANIFEST)
    assignments = manifest["assignments"]
    strata_order = ["arc_heavy", "revolve_other", "prismatic"]
    initial_ids = manifest.get("warm_start", {}).get("ids") or []

    metrics: Dict[int, Dict[str, Any]] = {}
    eval_summaries: Dict[int, Dict[str, Any]] = {}
    adapt_summaries: Dict[int, Dict[str, Any]] = {}
    finals: Dict[int, str] = {}
    adapt_stats: Dict[int, Dict[str, Any]] = {}

    for repeat in REPEATS:
        base = OUT_ROOT / "B4" / f"r{repeat}"
        metrics[repeat] = read_json(base / "metrics.json")
        eval_summaries[repeat] = read_json(base / "eval" / "cad_execution_summary.json")
        adapt_summaries[repeat] = read_json(base / "adapt" / "cad_execution_summary.json")
        run_dir = next((base / "adapt").glob("ace_run_*"))
        final_text = (run_dir / "final_playbook.txt").read_text(encoding="utf-8")
        finals[repeat] = final_text
        logs = list((run_dir / "detailed_llm_logs").glob("*.json"))
        roles = Counter(p.name.split("_")[0] for p in logs)
        prompt_tokens = completion_tokens = empty = 0
        for path in logs:
            rec = read_json(path)
            prompt_tokens += int(rec.get("prompt_num_tokens") or 0)
            completion_tokens += int(rec.get("response_num_tokens") or 0)
            if path.name.startswith("generator_") and rec.get("response_length") == 0:
                empty += 1
        adapt_stats[repeat] = {
            "logs": len(logs),
            "roles": dict(roles),
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "empty_generator_responses": empty,
        }

    m32 = eval32 = None
    eempty32 = None
    by_task32: Dict[str, Any] = {}
    if METRICS32.exists() and (OUT32 / "cad_execution_summary.json").exists():
        m32 = read_json(METRICS32)
        eval32 = read_json(OUT32 / "cad_execution_summary.json")
        by_task32 = {e["task_id"]: e for e in eval32["executions"]}
        run32 = next(OUT32.glob("ace_run_*"))
        eempty32 = sum(
            1 for path in (run32 / "detailed_llm_logs").glob("generator_*.json")
            if read_json(path).get("response_length") == 0
        )

    lines: List[str] = []
    add = lines.append
    add("# FutureCAD-50 warm-start B4 experiment (2026-12-17)")
    add("")
    add("> 单方法实验（B4 warm-start，2 个独立重复）；**没有 FutureCAD 上的对照组**。")
    add("> 旧 `results/clean_main`、`experiment_clean20` 等及其 `RESULTS*.md` 未被修改。")
    add("")
    add("## 1. Data")
    add("")
    add("- Raw: `data/FutureCAD/FutureCAD.jsonl` — 50 records manually curated by the user from FutureCAD")
    add("  (Li et al., 2026; CC BY 4.0), with their custom code rewritten to standard CadQuery.")
    add("- Import: `scripts/import_futurecad.py` → `data/curated/futurecad_50.jsonl`; ")
    add("  all **50/50 kept** (executed, valid BRep, constraints derived from the reference geometry).")
    add("  48 single-solid tasks and 2 two-solid tasks (`fc-0005`, `fc-0030`, expected_solid_count=2).")
    add("- Normalisation applied to reference programs: `__import__('copy').deepcopy(...)` →")
    add("  `import copy` + `copy.deepcopy(...)` (the sandbox now allows `copy`); appended")
    add("  `result = model` (ACE4CAD expects the final geometry in `result`).")
    add("- Split: fixed seed **20261217**, 25 train / 5 val / 20 test (`scripts/make_futurecad_split.py`);")
    add("  strata from the reference program: `arc_heavy` (≥2 threePointArc), `revolve_other`")
    add("  (revolve or exactly one threePointArc), `prismatic` (no arcs/revolve).")
    add("  Duplicate-geometry pairs `fc-0002/fc-0003` and `fc-0007/fc-0008` are kept together in train;")
    add("  the two-solid tasks are split fc-0005→train, fc-0030→test. Full manifest:")
    add("  `data/curated/futurecad_split_manifest.json`.")
    add("")
    add("| stratum | train | val | test |")
    add("|---|---|---|---|")
    for stratum in strata_order:
        counts = [sum(1 for v in assignments.values() if v["stratum"] == stratum and v["split"] == s) for s in ("train", "val", "test")]
        add(f"| {stratum} | {counts[0]} | {counts[1]} | {counts[2]} |")
    add(f"| total | {sum(1 for v in assignments.values() if v['split'] == 'train')} | {sum(1 for v in assignments.values() if v['split'] == 'val')} | {sum(1 for v in assignments.values() if v['split'] == 'test')} |")
    add("")
    add("## 2. Method")
    add("")
    add("- **B4 full method**: `playbook_mode=evolved`, `feedback_mode=evidence`, `grading_mode=constraints`,")
    add("  reflection + curator enabled, no ablation, `max_num_rounds=1`, `curator_frequency=1`, `num_epochs=1`,")
    add("  `playbook_token_budget=80000`, `max_tokens=16384`, temperature 0, deepseek-flash, thinking enabled / reasoning_effort high.")
    add("- **Warm start**: initial playbook = `app/seed/playbook.txt` (clean20 B4 r1 final_playbook, **35 entries**),")
    add("  together with its `playbook_meta.jsonl` / `playbook_audit.jsonl` copied into the adapt directory before the run.")
    add("  The online-modified 39-entry `app/state/playbook.txt` was NOT used.")
    add("- `scripts/run_experiment.py --initial-playbook app/seed/playbook.txt` (new option) was used for both repeats.")
    add("- `eval.cad.run` now derives `next_global_id` from the initial playbook, so new entries do not reuse old ids.")
    add("- Two independent repeats: r1, r2.")
    add("")
    add("## 3. Results — evaluation on the 20 held-out FutureCAD test tasks")
    add("")
    add("| repeat | constraint satisfaction | execution success | valid shape | LLM calls | prompt tok | completion tok |")
    add("|---|---|---|---|---|---|---|")
    rates = {k: [] for k in ("constraint_satisfaction_rate", "program_execution_success_rate", "valid_shape_rate")}
    for repeat in REPEATS:
        m = metrics[repeat]
        for k in rates:
            rates[k].append(float(m.get(k, 0.0)))
        add(f"| r{repeat} | {pct(m['constraint_satisfaction_rate'])} | {pct(m['program_execution_success_rate'])} | "
            f"{pct(m['valid_shape_rate'])} | {m.get('llm_calls')} | {m.get('prompt_tokens')} | {m.get('completion_tokens')} |")
    add(f"| mean ± std (sample) | {statistics.mean(rates['constraint_satisfaction_rate']):.3f} ± {std(rates['constraint_satisfaction_rate']):.3f} | "
        f"{statistics.mean(rates['program_execution_success_rate']):.3f} ± {std(rates['program_execution_success_rate']):.3f} | "
        f"{statistics.mean(rates['valid_shape_rate']):.3f} ± {std(rates['valid_shape_rate']):.3f} | | | |")
    add("")
    if m32 is not None:
        add("### Budget comparison — same r1 final Playbook, same 20 test tasks")
        add("")
        add("| budget | repeat | constraint satisfaction | execution success | valid shape | LLM calls | prompt tok | completion tok |")
        add("|---|---|---|---|---|---|---|---|")
        for repeat in REPEATS:
            m = metrics[repeat]
            add(f"| 16k | r{repeat} | {pct(m['constraint_satisfaction_rate'])} | {pct(m['program_execution_success_rate'])} | "
                f"{pct(m['valid_shape_rate'])} | {m.get('llm_calls')} | {m.get('prompt_tokens')} | {m.get('completion_tokens')} |")
        add(f"| **32k** | **r1** | **{pct(m32['constraint_satisfaction_rate'])}** | **{pct(m32['program_execution_success_rate'])}** | "
            f"**{pct(m32['valid_shape_rate'])}** | **{m32.get('llm_calls')}** | **{m32.get('prompt_tokens')}** | **{m32.get('completion_tokens')}** |")
        add("")
        add("The 32k row is a **post-hoc diagnostic eval_only** run: same r1 final Playbook (77 entries), same 20 test tasks,")
        add("same flags, only `max_tokens` changed from 16384 to 32768; it did not adapt and does not replace the pre-registered 16k results.")
        add("")
    add("### Per-stratum outcomes (passed / test tasks)")
    add("")
    add("| stratum | test n | r1 (16k) | r2 (16k) |" + (" r1 (32k) |" if m32 is not None else ""))
    add("|---|---|---|---|" + ("---|" if m32 is not None else ""))
    for stratum in strata_order:
        row = [f"| {stratum} | {sum(1 for t, v in assignments.items() if v['split']=='test' and v['stratum']==stratum)}"]
        for repeat in REPEATS:
            ex = eval_summaries[repeat]["executions"]
            n_total = sum(1 for e in ex if assignments.get(e["task_id"], {}).get("stratum") == stratum)
            n_ok = sum(1 for e in ex if assignments.get(e["task_id"], {}).get("stratum") == stratum
                       and e.get("status") == "success" and e.get("constraints_passed") is True)
            row.append(f"{n_ok}/{n_total}")
        if m32 is not None:
            ex = eval32["executions"]
            n_total = sum(1 for e in ex if assignments.get(e["task_id"], {}).get("stratum") == stratum)
            n_ok = sum(1 for e in ex if assignments.get(e["task_id"], {}).get("stratum") == stratum
                       and e.get("status") == "success" and e.get("constraints_passed") is True)
            row.append(f"{n_ok}/{n_total}")
        add(" | ".join(row) + " |")
    add("")
    add("### Failure types (eval)")
    add("")
    eempty = {}
    for repeat in REPEATS:
        run_dir = next((OUT_ROOT / "B4" / f"r{repeat}" / "eval").glob("ace_run_*"))
        logs = list((run_dir / "detailed_llm_logs").glob("generator_*.json"))
        eempty[repeat] = sum(1 for p in logs if read_json(p).get("response_length") == 0)
    add("| repeat | by_status | by_failure_type | empty generator responses |")
    add("|---|---|---|---|")
    for repeat in REPEATS:
        st = eval_summaries[repeat].get("stats", {})
        add(f"| r{repeat} | {json.dumps(st.get('by_status', {}), ensure_ascii=False)} | {json.dumps(st.get('by_failure_type', {}), ensure_ascii=False)} | {eempty[repeat]}/20 |")
    add("")
    add("The empty responses exhausted the 16k response-token cap during reasoning; the executor classifies the")
    add("resulting empty program as `syntax_error`.")
    for repeat in REPEATS:
        n_syn = int(eval_summaries[repeat].get("stats", {}).get("by_status", {}).get("syntax_error", 0))
        extra = n_syn - eempty[repeat]
        if extra:
            add(f"- r{repeat}: {n_syn} syntax_error = {eempty[repeat]} empty responses + {extra} non-empty malformed response(s).")
    if m32 is not None:
        st32 = eval32.get("stats", {})
        add("")
        add(f"- **32k r1**: by_status {json.dumps(st32.get('by_status', {}), ensure_ascii=False)}; "
            f"by_failure_type {json.dumps(st32.get('by_failure_type', {}), ensure_ascii=False)}; "
            f"empty generator responses {eempty32}/20.")
    add("")
    add("### Per-task outcomes (P = passed, . = not passed)")
    add("")
    add("| task | stratum | r1 (16k) | r2 (16k) |" + (" r1 (32k) |" if m32 is not None else ""))
    add("|---|---|---|---|" + ("---|" if m32 is not None else ""))
    by_task = {repeat: {e["task_id"]: e for e in eval_summaries[repeat]["executions"]} for repeat in REPEATS}
    for task_id in sorted(t for t, v in assignments.items() if v["split"] == "test"):
        cells = []
        for repeat in REPEATS:
            e = by_task[repeat].get(task_id, {})
            ok = e.get("status") == "success" and e.get("constraints_passed") is True
            cells.append("P" if ok else ".")
        if m32 is not None:
            e32 = by_task32.get(task_id, {})
            ok32 = e32.get("status") == "success" and e32.get("constraints_passed") is True
            cells.append("P" if ok32 else ".")
        add(f"| {task_id} | {assignments[task_id]['stratum']} | " + " | ".join(cells) + " |")
    add("")
    add("## 4. Adaptation / playbook growth")
    add("")
    add("| repeat | adapt executions | graded_correct | logs (gen/ref/cur) | prompt tok | completion tok | final entries | new ids | removed ids |")
    add("|---|---|---|---|---|---|---|---|---|")
    for repeat in REPEATS:
        summary = adapt_summaries[repeat]
        correct = sum(1 for e in summary["executions"] if e.get("status") == "success" and e.get("constraints_passed") is True)
        fin = finals[repeat]
        fin_ids = ids_of(fin)
        stats = adapt_stats[repeat]
        add(f"| r{repeat} | {len(summary['executions'])} | {correct} | {stats['roles'].get('generator',0)}/{stats['roles'].get('reflector',0)}/{stats['roles'].get('curator',0)} | "
            f"{stats['prompt_tokens']} | {stats['completion_tokens']} | {len(fin_ids)} | "
            f"{len(set(fin_ids) - set(initial_ids)) if initial_ids else '—'} | {len(set(initial_ids) - set(fin_ids)) if initial_ids else '—'} |")
    add("")
    add("- Initial warm-start playbook: 35 entries (clean20 B4 r1).")
    add("- Final playbooks are under `results/futurecad_b4/B4/r{1,2}/adapt/ace_run_*/final_playbook.txt`")
    add("  with matching `playbook_meta.jsonl` / `playbook_audit.jsonl`.")
    add("- **Chosen for the local app / committed seed: r1's final playbook** (pre-registered: first repeat).")
    add("")
    add("## 5. Notes and limitations")
    add("")
    add("- **No control group on FutureCAD**: numbers describe warm-start B4 only; they cannot be compared to the old")
    add("  clean20 hard-task B0–B4 numbers (different tasks, adapt set, initial playbook and budget).")
    add("- **16k response budget**: at `max_tokens=16384` a large share of test generations returned an empty response")
    add("  (reasoning exhausted the budget; the app default is 32k). The pre-registered eval numbers therefore reflect this budget limitation.")
    add("  A post-hoc **32k eval_only** with the same r1 final playbook and the same 20 tasks is reported in the budget-comparison table above;")
    add("  it changes only the response budget, does not adapt, and does not replace the pre-registered 16k results.")
    add("- Task constraints were derived from the FutureCAD reference geometry (bbox/volume/area/holes/topology);")
    add("  the `area` tolerance is the strict 1e-5 used by the existing import pipeline. Two near-equal-diameter hole")
    add("  cases required merging overlapping hole groups in `cadkit.features.derive_hole_spec` so that all 50")
    add("  reference programs pass their own constraints (`50/50` self-check).")
    add("- The warm-start experiment uses the previous clean B4 r1 adapted playbook; results cannot attribute improvements")
    add("  to warm start or to the new data because there is no cold-start or old-data control in this run.")
    add("")
    OUT_DOC.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("wrote", OUT_DOC)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
