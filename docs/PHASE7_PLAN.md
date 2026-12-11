# Phase 7 实施方案：对照实验与消融

> 前置：Phase 6 已完成。`pytest tests/cad` → 197 passed；闭环 demo 跑通（adapt 产出 6 条经验 → v0/v1 对比），B0 基线开关实测可用。
> 目标：在重建后的任务基准上，用 B0–B4 + 4 组消融回答 RQ1–RQ4；产出 `docs/RESULTS.md` 与可复现的实验脚本。

---

## 0. 前置测量（2026-12-11 完成）

| 测量 | 结果 | 结论 |
|---|---|---|
| B0 × 自建 30 条 | 29/30 = 96.7% | 合成集饱和 |
| 判分探针（孔位移） | 同体积同 bbox → 原判分 PASS | 判分维度不足 |
| B0 × 自建 36 条（已加 Level 3 判分与新族） | 35/36 = 97.2% | 仍饱和 |
| B0 × 外部 Text-to-CadQuery 30 条 | **14/30 = 46.7%** | **外部集有实验需要的区分度** |

因此：

1. 主实验数据集改为**外部 120 条**（`eval/cad/data/external_t2cq_120.jsonl`，`external_config.json`，单位 m）；
2. 自建 36 条保留为**适应集**（offline 训练的 train/val）与「同族迁移」对照；
3. Level 3 判分（holes / through_all / wall_thickness）已实现并接入 validator。

## 0.1 Phase 7A：已完成（详见 docs/PROGRESS.md）

已在 `cadkit/validator.py` 增加可从 B-Rep 确定性计算的约束（证据来自 `cadkit/geometry_inspector` 的圆柱/平面输出）：

| 约束 | 状态 | 判定依据 |
|---|---|---|
| `holes` | 已实现 | 圆柱面凹凸分类（法向 vs 径向）→ 按半径分组 → 数量/直径/位置/通盲 |
| `through_all` | 已实现 | `BRepClass3d_SolidClassifier` 在孔两端外取点，均在外才算通 |
| `wall_thickness` | 已实现（近似） | 对向平行平面距离；只对壳类零件派生 |
| `topology` | ✅ 已实现 | 参考几何的 `faces`/`cylinders` 计数（不派生 edges，避免误杀等价解），容差可调 |
| `coaxial` | 未做 | 当前用位置/轴向等价检查代替 |
| `slot_orientation` | 未做 | 槽端两圆柱位置 + 侧平面法向 |

## 0.2 Phase 7A：数据集（已完成 36 条合成 + 120 条外部）

**合成集**（`cad_seed`，18/9/9）：在原有 30 条上新增 4 个更难族 `shell`（抽壳/薄壁）、`loft`（圆台）、`multi_body`（双实体）、`interaction`（孔与槽相切、先孔后圆角）。所有约束由参考几何派生。

| 计划中的族 | 状态 |
|---|---|
| `shell` / `loft` / `multi_body` / `interaction` | 已加入 |
| `revolve` / `sweep` | 未加入：参考程序在当前 CadQuery 版本下产出退化实体（体积 0 / 负体积），需先修程序 |
| `tight_tol` | 暂缓（模型调用精确内核，收紧公差不能制造难度） |

**外部集**（`cad_ext`）：`ricemonster/Text-to-CadQuery` 的 4 MB 切片 → `scripts/import_external_tasks.py` 导入 120 条（109 单实体 / 9 双实体 / 2 三实体，45 条含孔），约束由参考程序派生，单位 m。

**难度实测**：合成 36 条 B0 = 97.2%（饱和）；外部 30 条 B0 = 46.7%（可用）。因此 7B 主实验用外部集，合成集作适应集与同族迁移对照。

**筛选**：7B 前对外部 120 条跑一次 B0 三次筛选，剔除通过率 = 1 的饱和样本（成本约 360 次调用，可分批）。

**版本管理**：合成集保持 `cad_seed`；外部集 `external_config.json`；两者用 `--data_config` 切换。

## 0.3 成本估计

| 步骤 | 状态 / LLM 调用 |
|---|---|
| Level 3 判分实现 | 已完成，0 |
| 合成数据集（36 条） | 已完成，0（本地内核算 GT） |
| 外部数据集导入（120 条） | 已完成，0（本地执行参考程序） |
| B0 摸底（36 合成 + 30 外部） | 已完成，66 |
| 7B-0 外部集难度筛选（120 × 3） | 待做，~360 |
| 7B-1 生成集筛选（200 × 2，8k） | 进行中，400 |
| 7B-2 预实验（B0 vs B4 × 30 × 2） | 待做，~200 |
| 7B-3 全量（5 组 × 60 × 3） | 可选，~1200 |
| 消融（4 组 × 40 × 1） | 待做，~160 |

建议顺序：先 7B-0 筛选 → 7B-1 预实验（40 条）→ 看效应量再决定是否 7B-2 全量。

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
| 数据 | 适应：生成的 140/30（train/val）；测试：生成集经 B0 筛选后的子集 + 87 条外部廉价探针 |
| 重复次数 | 每任务 3 次（thinking 模式非确定性，必须报均值±标准差） |

预算差异必须**如实报告**：B3/B4 每次错题会多一轮反思 + 重新生成。表格里同时给出 LLM 调用数、token、CAD 墙钟时间。

## 3. 执行脚本

新增 `scripts/run_experiment.py`：

```
python scripts/run_experiment.py --out results/experiments --groups B0,B1,B2,B3,B4 --repeats 2 --limit 40
```

（`--limit` 对应试验的测试任务数；先 40 条 × 2 次，再决定是否扩到 120 条 × 3 次。）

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
