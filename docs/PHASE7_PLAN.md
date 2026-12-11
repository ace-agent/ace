# Phase 7 实施方案：对照实验与消融

> 前置：Phase 6 已完成。`pytest tests/cad` → 197 passed；闭环 demo 跑通（adapt 产出 6 条经验 → v0/v1 对比），B0 基线开关实测可用。
> 目标：在 30 条任务基准上，用 B0–B4 + 4 组消融回答 RQ1–RQ4；产出 `docs/RESULTS.md` 与可复现的实验脚本。
> 前提：Phase 6 的 demo 在 2 条测试任务上 Δ=0（模型本来就能做对），因此 **Phase 7 的测试集必须包含模型在无经验时确实失败的任务**，否则无法测出迁移收益。

---

## 1. 实验矩阵

| 组 | 名称 | `--playbook-mode` | `--feedback-mode` | `--no-reflection` | 回答的问题 |
|---|---|---|---|---|---|
| B0 | No Memory | `none` | – | ✓ | 下界 |
| B1 | Static Prompt | `static` | – | ✓ | 固定规则够不够 |
| B2 | Retrieved Notes | `retrieved` | – | ✓ | 「有历史经验但不反思」够不够 |
| B3 | ACE-style Text | `evolved` | `text` | ✗ | 纯文本反思（官方 ACE 形态） |
| B4 | ACE4CAD Full | `evolved` | `evidence` | ✗ | 几何证据 + CAD Playbook |

消融（都基于 B4，只关一个组件）：

| 组 | 关闭的东西 | 实现 |
|---|---|---|
| A1 | 证据（= B3） | `--feedback-mode text` |
| A2 | applicability | `--ablate-applicability`（写 sidecar 时丢掉 applicability） |
| A3 | 去重/淘汰/晋升 | `--ablate-curation-passes`（`CadCurator` 只写 meta，不做 dedup/prune/promote） |
| A4 | 几何验证的判分（只用执行状态） | `--grading-mode execution`：`status == success` 即算对，忽略 constraints |

> A4 是 RQ2 的关键：它区分「几何验证只是更严的评分」与「几何验证提供了反思所需的信息」。

## 2. 控制变量（必须逐项固定并写入 `run_config.json`）

| 变量 | 取值 |
|---|---|
| 模型 / 思考模式 | `configs/llm/deepseek_flash_high.json`（`deepseek-flash` + `thinking=enabled` + `reasoning_effort=high`） |
| temperature / max_tokens | 0.0 / 8192 |
| `max_num_rounds` | 1（B3/B4 用；B0–B2 无反思） |
| `curator_frequency` | 1 |
| `num_epochs` | 1 |
| `test_workers` | 2 |
| CAD 超时 / round-trip | 120 s / 开 |
| 数据 | 同一份 `cad_seed`（train 15 / val 7 / test 8） |
| 重复次数 | 每任务 3 次（thinking 模式非确定性，必须报均值±标准差） |

预算差异必须**如实报告**：B3/B4 每次错题会多一轮反思 + 重新生成。表格里同时给出 LLM 调用数、token、CAD 墙钟时间。

## 3. 执行脚本

新增 `scripts/run_experiment.py`：

```
python scripts/run_experiment.py --out results/experiments --groups B0,B1,B2,B3,B4 --repeats 3
```

职责：

1. 对每个 (group, repeat) 生成唯一目录 `results/experiments/<group>/r<k>/`；
2. 调用 `eval.cad.run`（参数见 §1），支持 `--skip-adapt` 复用同一份适应结果（B3/B4 共用一次 adapt 是**不允许**的，必须各自独立适应，否则组间不独立）；
3. 每次运行后调用 `eval.cad.metrics.compute_metrics`，把结果追加到 `results/experiments/results.jsonl`；
4. `--resume`：已存在 `metrics.json` 的 (group, repeat) 跳过，便于分批跑；
5. 结束后调用 `aggregate_metrics` 生成 `results/experiments/summary.json` 与 `docs/RESULTS.md` 的表格骨架。

预计调用量（粗算）：每任务约 2–4 次 LLM 调用（B0–B2）或 4–8 次（B3/B4）；8 测试任务 × 3 次 × 5 组 ≈ 500–900 次调用。**必须分批跑**，`--resume` 兜底。

## 4. 需要补的代码（Phase 7 前完成）

| 文件 | 改动 |
|---|---|
| `eval/cad/data_processor.py` | `grading_mode`: `constraints`（默认）/ `execution`（A4） |
| `eval/cad/playbook.py` | `ablate_applicability` / `ablate_curation_passes` 两个开关（默认关） |
| `eval/cad/run.py` | 透传上述三个开关，写入 `run_config.json` |
| `scripts/run_experiment.py` | 矩阵执行 + 聚合 + 生成 `RESULTS.md` 骨架 |
| `tests/cad/test_ablations.py` | 每个开关的行为测试（不需要 API） |

## 5. 分析口径

| 指标 | 报告方式 |
|---|---|
| 约束满足率 / 执行成功率 / 有效率 | 8 任务 × 3 次的均值 ± 标准差 |
| 跨族迁移 | 按 `metadata.family` 分组，比较训练族与测试族的表现差 |
| 失败类型分布 | `by_failure_type` 归一化后的堆叠比例 |
| 经验质量 | `non_parametric_entry_rate`、`evidence_coverage_rate`、helpful/harmful、条目数 |
| 成本 | LLM 调用数、prompt/completion token、CAD 墙钟 |
| 显著性 | 任务级配对比较（B4 vs B3）：符号检验 + bootstrap 95% CI（8 任务样本小，必须说明局限） |

**必须报告的负结果**：若 B4 不优于 B3，或 Δ 在噪声内，就如实写；论文主张改为「几何证据提高诊断质量（可量化：失败类型定位准确率、非参数化率），而非必然提高成功率」。

## 6. 一个补充指标：诊断准确率

现有指标只测「做对没有」。RQ2 还关心「反思说对了没有」。新增 `eval/cad/diagnosis.py`：

- 对已知注入失败的样本（例如故意把槽刀单向拉伸）跑 B3/B4 的 Reflector；
- 人工/规则判定反思是否指向真实原因（`failure_type` 与 `failed_checks` 给定 ground truth）；
- 规则版：检查 reflection 是否引用了与真实失败原因对应的 `evidence_ref`（B3 无证据，直接判「无法定位」）；
- 输出 `diagnosis_accuracy`，作为 B3/B4 的补充对比。

## 7. 验收标准

1. `--groups B0` 与 `--groups B4` 各 1 次重复能跑通并写入 `results.jsonl`；
2. `summary.json` 的字段与 §5 表格一一对应；
3. 5 组 × 3 次的 `run_config.json` 除被控变量外可以逐字段 diff（脚本内置检查）；
4. `docs/RESULTS.md` 只从产物生成，不手写数字；
5. 官方 `pytest tests/cad` 全绿。

## 8. 风险与对策

| 风险 | 表现 | 对策 |
|---|---|---|
| 测试任务太容易 | 所有组 100%，无差异 | 先跑 B0 摸底；把 B0 已通过的任务标为「饱和」，补充更难的组合任务（跨族、多约束） |
| 预算不公平 | B4 多花 token 却被说成「更强」 | 同时报告成本；必要时报告等预算（固定调用数）版本 |
| 非确定性 | 同组 3 次差异大 | 报均值±std；固定 thinking 设置；记录每次 `run_config.json` |
| 限流 | 429 | 已内置重试；`test_workers=2`；分批 + `--resume` |
| 小样本 | 8 任务显著性弱 | 明确声明为初步实验；Phase 8 可扩到 50+ 任务 |
