# Phase 7 实施方案：对照实验与消融

> 前置：Phase 6 已完成。`pytest tests/cad` → 197 passed；闭环 demo 跑通（adapt 产出 6 条经验 → v0/v1 对比），B0 基线开关实测可用。
> 目标：在重建后的任务基准上，用 B0–B4 + 4 组消融回答 RQ1–RQ4；产出 `docs/RESULTS.md` 与可复现的实验脚本。

---

## 0. 前置测量（2026-12-11 已完成，结论改变了计划）

B0 摸底（空 playbook、无反思、30 条任务、`test_workers=2`）：

| 项目 | 结果 |
|---|---|
| 总体 | **29/30 = 96.7%**（唯一失败 `cad-seed-026` 为 `syntax_error`） |
| 按族 | basic 6/6、hole 7/8、fillet 5/5、cut 5/5、combo 5/5、boss 1/1 |
| 判分探针 | `cad-seed-005` 的 4 个孔从 (±20,±12) 移到 (±10,±5)：**同体积同包围盒 → PASS** |

结论：

1. **当前数据集饱和**，所有对照组会落在 ~97%，无区分度；
2. **判分维度不足**：孔位、槽方向、通盲等语义错误无法被判出，这既高估 B0，也会让 Reflector 学到错误经验。

因此把 Phase 7 拆成 **7A（判分与数据集升级）** 与 **7B（实验矩阵）** 两段。

## 0.1 Phase 7A：Level 3 判分

在 `cadkit/validator.py` 增加可从 B-Rep 确定性计算的约束（全部由 `cadkit.geometry_inspector` 的圆柱/平面证据推导）：

| 约束 | 定义 | 判定依据 |
|---|---|---|
| `holes` | `{"count": n, "diameter": d, "positions": [[x,y], ...], "tolerance": t}` | 按半径聚类圆柱面 → 数量、半径、轴线位置（投影到法向平面） |
| `through_all` | bool | 圆柱面轴向范围覆盖整个 bbox 沿该轴长度 |
| `wall_thickness` | `{"target": t, "tolerance": t}` | 平行平面面距（或圆柱内外半径差） |
| `coaxial` | `[[axis_id_a, axis_id_b], ...]` | 圆柱轴线共线判定（方向平行 + 线上距离） |
| `slot_orientation` | `{"axis": "x"/"y", "width": w}` | 槽侧平面法向 + 两圆柱端面半径 |

实现要点：`geometry_inspector` 需要额外输出 `cylinders[].axis_location`（已有）与 `radial_extent`（沿轴的最小/最大参数），以及面邻接。先做 `holes` + `through_all` + `wall_thickness` 三项即可覆盖大多数任务。

## 0.2 Phase 7A：`cad_seed_v2` 数据集

**设计原则**：难度来自「多个约束同时成立」与「需要正确操作顺序」，而不是数值更大。

| 族 | 新增内容 | 为什么难 |
|---|---|---|
| `shell` | 抽壳成空心盒（`shell`） | 壁厚与开口面选择易错 |
| `revolve` | 旋转体（`revolve`） + 轴向孔 | 草图平面/轴线选择 |
| `sweep` | 沿路径扫掠的端部圆角杆 | 路径与 profile 平面关系 |
| `loft` | 两截面放样 | 截面匹配与方向 |
| `multi_hole` | 孔阵列 + 不同孔径/沉头混排 | 先布尔后孔的次序 |
| `interaction` | 槽与孔相交、圆角与孔相切 | 特征交互导致内核失败 |
| `multi_body` | 2 个实体 + 相对位置约束 | 实体计数与相对定位 |
| `tight_tol` | 曲面特征 + 体积容差 1e-5 | 近似误差会被判错 |

**规模**：目标 50–60 条（train 28–32 / val 10 / test 12–15），每族 6–10 条，且每族有 **参数变体**（同族不同尺寸/位置），用于测「同族迁移」与「跨族迁移」。

**外部有效性（v2b，见 `docs/DATASET_STRATEGY.md`）**：从 UniCAD（CC BY 4.0）或 Text-to-CadQuery（CC BY-NC-SA 4.0）抽 50–100 条，经 `scripts/import_external_tasks.py` 转换（执行参考程序 → 用 inspector 派生约束 → B0 筛选），只用于外部有效性表，不参与主消融；许可与来源必须写入仓库。

**难度筛选（必须做）**：对每条候选任务跑 B0 三次（`eval_only`，1 次调用/条），只保留 B0 通过率 ∈ [0, 2/3] 的任务；目标整体 B0 ≈ 30–50%。通过率 = 1 的任务进「饱和池」，不进基准（但保留用于案例分析）。

**版本管理**：`eval/cad/data/cad_seed_v2_{train,val,test}.jsonl` + `cad_config_v2.json`；v1 保留不动，用于对比与回归。

## 0.3 成本估计

| 步骤 | LLM 调用 |
|---|---|
| Level 3 判分实现 | 0（纯代码） |
| 数据集构建（参考程序跑 GT） | 0（本地内核） |
| B0 难度筛选（60 条 × 3 次） | ~180 |
| Phase 7B 完整矩阵（5 组 × 12 测试 × 3 次） | ~600–900 |
| 消融 4 组 × 12 × 1 次 | ~200 |

总计约 1000–1300 次调用。建议先做 7A 的筛选，把测试集缩到 12 条高信息量任务，避免在饱和任务上浪费预算。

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
