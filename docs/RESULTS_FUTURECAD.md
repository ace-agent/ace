# FutureCAD-50 warm-start B4 experiment (2026-12-17)

> 单方法实验（B4 warm-start，2 个独立重复）；**没有 FutureCAD 上的对照组**。
> 旧 `results/clean_main`、`experiment_clean20` 等及其 `RESULTS*.md` 未被修改。

## 1. Data

- Raw: `data/FutureCAD/FutureCAD.jsonl` — 50 records manually curated by the user from FutureCAD
  (Li et al., 2026; CC BY 4.0), with their custom code rewritten to standard CadQuery.
- Import: `scripts/import_futurecad.py` → `data/curated/futurecad_50.jsonl`; 
  all **50/50 kept** (executed, valid BRep, constraints derived from the reference geometry).
  48 single-solid tasks and 2 two-solid tasks (`fc-0005`, `fc-0030`, expected_solid_count=2).
- Normalisation applied to reference programs: `__import__('copy').deepcopy(...)` →
  `import copy` + `copy.deepcopy(...)` (the sandbox now allows `copy`); appended
  `result = model` (ACE4CAD expects the final geometry in `result`).
- Split: fixed seed **20261217**, 25 train / 5 val / 20 test (`scripts/make_futurecad_split.py`);
  strata from the reference program: `arc_heavy` (≥2 threePointArc), `revolve_other`
  (revolve or exactly one threePointArc), `prismatic` (no arcs/revolve).
  Duplicate-geometry pairs `fc-0002/fc-0003` and `fc-0007/fc-0008` are kept together in train;
  the two-solid tasks are split fc-0005→train, fc-0030→test. Full manifest:
  `data/curated/futurecad_split_manifest.json`.

| stratum | train | val | test |
|---|---|---|---|
| arc_heavy | 8 | 2 | 7 |
| revolve_other | 3 | 1 | 2 |
| prismatic | 14 | 2 | 11 |
| total | 25 | 5 | 20 |

## 2. Method

- **B4 full method**: `playbook_mode=evolved`, `feedback_mode=evidence`, `grading_mode=constraints`,
  reflection + curator enabled, no ablation, `max_num_rounds=1`, `curator_frequency=1`, `num_epochs=1`,
  `playbook_token_budget=80000`, `max_tokens=16384`, temperature 0, deepseek-flash, thinking enabled / reasoning_effort high.
- **Warm start**: initial playbook = `app/seed/playbook.txt` (clean20 B4 r1 final_playbook, **35 entries**),
  together with its `playbook_meta.jsonl` / `playbook_audit.jsonl` copied into the adapt directory before the run.
  The online-modified 39-entry `app/state/playbook.txt` was NOT used.
- `scripts/run_experiment.py --initial-playbook app/seed/playbook.txt` (new option) was used for both repeats.
- `eval.cad.run` now derives `next_global_id` from the initial playbook, so new entries do not reuse old ids.
- Two independent repeats: r1, r2.

## 3. Results — evaluation on the 20 held-out FutureCAD test tasks

| repeat | constraint satisfaction | execution success | valid shape | LLM calls | prompt tok | completion tok |
|---|---|---|---|---|---|---|
| r1 | 0.350 | 0.350 | 0.350 | 20 | 317169 | 235332 |
| r2 | 0.250 | 0.350 | 0.350 | 20 | 317129 | 231741 |
| mean ± std (sample) | 0.300 ± 0.071 | 0.350 ± 0.000 | 0.350 ± 0.000 | | | |

### Budget comparison — same r1 final Playbook, same 20 test tasks

| budget | repeat | constraint satisfaction | execution success | valid shape | LLM calls | prompt tok | completion tok |
|---|---|---|---|---|---|---|---|
| 16k | r1 | 0.350 | 0.350 | 0.350 | 20 | 317169 | 235332 |
| 16k | r2 | 0.250 | 0.350 | 0.350 | 20 | 317129 | 231741 |
| **32k** | **r1** | **0.350** | **0.400** | **0.400** | **20** | **317169** | **428767** |

The 32k row is a **post-hoc diagnostic eval_only** run: same r1 final Playbook (77 entries), same 20 test tasks,
same flags, only `max_tokens` changed from 16384 to 32768; it did not adapt and does not replace the pre-registered 16k results.

### Per-stratum outcomes (passed / test tasks)

| stratum | test n | r1 (16k) | r2 (16k) | r1 (32k) |
|---|---|---|---|---|
| arc_heavy | 7 | 0/7 | 0/7 | 0/7 |
| revolve_other | 2 | 0/2 | 0/2 | 0/2 |
| prismatic | 11 | 7/11 | 5/11 | 7/11 |

### Failure types (eval)

| repeat | by_status | by_failure_type | empty generator responses |
|---|---|---|---|
| r1 | {"syntax_error": 13, "success": 7} | {"syntax_error": 13} | 13/20 |
| r2 | {"syntax_error": 13, "success": 7} | {"syntax_error": 13, "dimension_mismatch": 1, "unexpected_solid_count": 1} | 12/20 |

The empty responses exhausted the 16k response-token cap during reasoning; the executor classifies the
resulting empty program as `syntax_error`.
- r2: 13 syntax_error = 12 empty responses + 1 non-empty malformed response(s).

- **32k r1**: by_status {"syntax_error": 12, "success": 8}; by_failure_type {"syntax_error": 12, "dimension_mismatch": 1}; empty generator responses 12/20.

### Per-task outcomes (P = passed, . = not passed)

| task | stratum | r1 (16k) | r2 (16k) | r1 (32k) |
|---|---|---|---|---|
| fc-0000 | arc_heavy | . | . | . |
| fc-0004 | arc_heavy | . | . | . |
| fc-0009 | prismatic | P | . | P |
| fc-0014 | arc_heavy | . | . | . |
| fc-0015 | arc_heavy | . | . | . |
| fc-0016 | prismatic | P | P | . |
| fc-0017 | arc_heavy | . | . | . |
| fc-0018 | prismatic | . | . | P |
| fc-0021 | prismatic | . | . | . |
| fc-0023 | prismatic | . | P | . |
| fc-0024 | prismatic | P | P | P |
| fc-0025 | arc_heavy | . | . | . |
| fc-0027 | prismatic | P | P | P |
| fc-0029 | revolve_other | . | . | . |
| fc-0030 | prismatic | . | . | . |
| fc-0031 | arc_heavy | . | . | . |
| fc-0036 | prismatic | P | . | P |
| fc-0037 | revolve_other | . | . | . |
| fc-0039 | prismatic | P | P | P |
| fc-0049 | prismatic | P | . | P |

## 4. Adaptation / playbook growth

| repeat | adapt executions | graded_correct | logs (gen/ref/cur) | prompt tok | completion tok | final entries | new ids | removed ids |
|---|---|---|---|---|---|---|---|---|
| r1 | 44 | 28 | 62/25/25 | 1149222 | 748580 | 77 | 42 | 0 |
| r2 | 45 | 24 | 63/25/25 | 1165367 | 789142 | 79 | 44 | 0 |

- Initial warm-start playbook: 35 entries (clean20 B4 r1).
- Final playbooks are under `results/futurecad_b4/B4/r{1,2}/adapt/ace_run_*/final_playbook.txt`
  with matching `playbook_meta.jsonl` / `playbook_audit.jsonl`.
- **Chosen for the local app / committed seed: r1's final playbook** (pre-registered: first repeat).

## 5. Notes and limitations

- **No control group on FutureCAD**: numbers describe warm-start B4 only; they cannot be compared to the old
  clean20 hard-task B0–B4 numbers (different tasks, adapt set, initial playbook and budget).
- **16k response budget**: at `max_tokens=16384` a large share of test generations returned an empty response
  (reasoning exhausted the budget; the app default is 32k). The pre-registered eval numbers therefore reflect this budget limitation.
  A post-hoc **32k eval_only** with the same r1 final playbook and the same 20 tasks is reported in the budget-comparison table above;
  it changes only the response budget, does not adapt, and does not replace the pre-registered 16k results.
- Task constraints were derived from the FutureCAD reference geometry (bbox/volume/area/holes/topology);
  the `area` tolerance is the strict 1e-5 used by the existing import pipeline. Two near-equal-diameter hole
  cases required merging overlapping hole groups in `cadkit.features.derive_hole_spec` so that all 50
  reference programs pass their own constraints (`50/50` self-check).
- The warm-start experiment uses the previous clean B4 r1 adapted playbook; results cannot attribute improvements
  to warm start or to the new data because there is no cold-start or old-data control in this run.

