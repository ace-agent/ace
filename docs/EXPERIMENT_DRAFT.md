# 实验章节初稿（Experiment draft）

> 状态：草稿，数字全部来自 `results/` 产物（`metrics.json` / `cad_execution_summary.json`），
> 由 `scripts/build_results.py` 生成 `docs/RESULTS*.md`；本文件只做组织与解释。
> 最后更新：2026-12-16（干净 20 条适应集版本，2 次重复；主表与消融已更新，见第 4/5 节）。
> 注：本文件在 2026-12-13 为 2 次重复版本；加入第 3 次重复后，主结论保留、
> 消融的显著性减弱（见第 5 节），B4 也不再是零回归（19→5 次弄坏）。

## 1. 研究问题

| 编号 | 问题 | 对应实验 |
|---|---|---|
| RQ1 | 几何验证能否转化为可复用的 CAD 经验？ | B0 vs B4 |
| RQ2 | 增益是否来自**几何证据**，而非纯文本反思？ | B3 vs B4 |
| RQ3 | 经验的结构化（applicability）是否必要？ | A2 |
| RQ4 | 整理机制（去重/晋升/淘汰/剪枝）是否必要？ | A3 |
| RQ5 | 经验能否跨零件族迁移？ | 双向跨族 |

## 2. 实验设置

### 2.1 任务与数据

- **任务形态**：单实体 CAD 建模，自然语言 → CadQuery 程序 → STEP。
- **参考几何**：每个任务的参考程序由模板 + 采样参数生成，GT 由 OCCT 内核实测（体积/包围盒/孔/拓扑/面积），
  不存在人工标注误差（`scripts/generate_tasks.py`）。
- **任务族**：`hard_plate`（多孔 + 凹槽 + 竖边圆角 + 不对称孔位）、`hard_housing`（凹槽 + 四角孔 +
  竖边圆角）——4–5 个相互作用特征。
- **测试集**：**28 条**（hard_housing 16 / hard_plate 12），从 100 条候选中筛出（见 2.3）。
- **适应集**：10 条同分布硬任务（与测试集不重叠）。
- **预算**：generator `max_tokens = 16384`、`temperature = 0`、`deepseek-flash` + `thinking=enabled`
  + `reasoning_effort=high`。

### 2.2 判分（Level 0–3）

| 层级 | 内容 |
|---|---|
| L0 | 程序可执行、产出的 STEP 可读回、单实体、BRep 有效 |
| L1 | 包围盒尺寸（容差 0.01 mm） |
| L2 | 体积（相对容差 1e-3）、**表面积**（相对容差 1e-5） |
| L3 | 孔：数量/直径/位置（0.05 mm）/通盲；凹槽深度；壁厚；拓扑（圆柱轴线数） |

两个设计决定（均有回归测试）：

1. **按轴线合并圆柱面**：OCCT 可能把一个孔拆成两个半圆柱面（取决于布尔构造方式），
   按面计数会把 1 个孔算成 2 个。现在按「轴线 + 半径」合并，几何正确的替代构造不再被误判。
2. **表面积作为形状守卫**：面积与构造方式无关；0.01 mm 倒角会改变面积但几乎不改变体积，
   `area` 能抓住，而 `topology.faces` 会因为构造差异误伤。

### 2.3 难度校准协议

难度不是数据集的固有属性，而是**关于模型与预算**的。校准必须与实验同预算：

1. 候选任务用 B0 在**实验预算（16k）**下跑 **3 次**；
2. 只保留通过率 ∈ [1/3, 2/3] 的任务；
3. 撞 token 上限的任务判 `infeasible_budget` 剔除（避免把"截断"当成"不会做"）。

校准结果：100 条候选（两批 60 + 40）→ 23 条中间难度；
另有 20 条不可解（0/3）、16 条饱和（3/3）、37 条撞上限（16k 下 37%）。

## 3. 对照组

| 组 | 记忆 | 反思 | 反馈 | 说明 |
|---|---|---|---|---|
| B0 | 无 | 无 | – | 下界 |
| B1 | 静态规则（9 条手写 CAD 规则） | 无 | – | "有知识但不更新" |
| B2 | 检索笔记（某次真实跑批的 5 条快照） | 无 | – | "检索但不验证" |
| B3 | ACE Playbook | 有 | **纯文本**（官方 `environment_feedback`） | ACE 原版机制 |
| **B4** | CAD Playbook（sidecar 元数据） | 有 | **几何证据 brief** | 本文方法 |
| A2 | 同 B4 | 有 | 证据 | **去掉 applicability 元数据** |
| A3 | 同 B4 | 有 | 证据 | **关闭去重/晋升/淘汰/剪枝** |

所有组共用同一入口（`eval.cad.run`），组间差异只由 CLI 开关决定，并记录在每次运行的
`run_config.json` 中（可审计）。

## 4. 主结果（28 条测试任务；干净适应集 20 条）

B3/B4/A2/A3 的适应集为 **20 条与测试集零重叠的硬任务**（2 次重复）；B0/B1/B2 不涉及适应，
沿用同一测试集的参考运行（3 次重复，不受适应集影响）。完整表见 `docs/RESULTS.md`。

| 组 | 约束满足率 | 执行成功率 | housing | plate | 重复 |
|---|---|---|---|---|---|
| B0 | 0.690 ± 0.149 | 0.714 | 33/48 | 25/36 | 3 |
| B1 | 0.667 ± 0.041 | 0.738 | 34/48 | 22/36 | 3 |
| B2 | 0.595 ± 0.197 | 0.655 | 29/48 | 21/36 | 3 |
| B3 | 0.768 ± 0.126 | 0.839 | 26/32 | 17/24 | 2 |
| **B4** | **0.911 ± 0.076** | **0.946** | **28/32** | **23/24** | 2 |

配对比较（同一重复内的任务 × 重复；单侧符号检验）：

| 比较 | 修好 | 弄坏 | p |
|---|---|---|---|
| B0 → B1 | 20 | 22 | 0.678 |
| B0 → B2 | 12 | 20 | 0.945（更差） |
| B0 → B3 | 19 | 10 | 0.068 |
| **B0 → B4** | **18** | **1** | **0.00004** |
| B1 → B3 | 13 | 8 | 0.192 |
| B1 → B4 | 15 | 2 | 0.0012 |
| B2 → B3 | 22 | 6 | 0.0019 |
| B2 → B4 | 25 | 1 | < 1e-5 |
| **B3 → B4** | **12** | **4** | **0.038** |

要点：

1. **固定知识没有稳定收益**：B1（0.667）与 B0 无显著差异；B2（检索快照）低于 B0；
2. **B3 相对 B0 只是边缘显著**（19/10，p=0.068），且明显低于 B4（0.768 vs 0.911）；
3. **B4 同时显著优于 B0（p<0.0001）和 B3（p=0.038）**，且只弄坏 1 条（对 B0）；
4. 逐次重复的波动大（B3: 0.857 / 0.679；B4: 0.964 / 0.857），单次重复结论不可靠。

## 5. 消融（干净适应集 20 条，28 条测试，2 次重复）

| 组 | 约束满足率 | housing | plate | 相对 B4 | 修好/弄坏 | p |
|---|---|---|---|---|---|---|
| B4 | 0.911 | 28/32 | 23/24 | – | – | – |
| A2（去 applicability） | 0.857 | 28/32 | 20/24 | −0.054 | 8/5 | 0.29 |
| A3（去整理机制） | 0.929 | 28/32 | 24/24 | +0.018 | 4/5 | 0.75 |

**结论（必须如实报告）**：在 20 条干净适应集、2 次重复下：

- A2 与 B4 的差异不显著（p=0.29），点估计方向 A2 < B4；
- A3（关闭去重/晋升/淘汰/剪枝）**数值上略高于 B4**（0.929 vs 0.911），差异不显著（p=0.75），
  plate 族甚至 24/24 全对；
- A2 vs A3：A3 略高（7/3，p=0.17）。

也就是说，**扩大适应集并没有让"结构化元数据 / 整理机制"的贡献变得显著**；当前证据只支持
"证据驱动的反思 + 可更新的手册"整体有效，不能主张 applicability 或剪枝/晋升机制本身有可测收益。
这两个机制在更大多样本/更长适应周期下是否显现，需要后续实验。

## 6. 跨族迁移（干净适应集，单次）

适应：用另一族的 10 条干净任务；测试：该族全部测试任务（housing 16 / plate 12）。
B0 基线为 clean_main 的 3 次重复合并。

| 方向 | 测试族 | B0 | B4 跨族 | B4 同族（参考） | vs B0 |
|---|---|---|---|---|---|
| plate → housing | hard_housing (16) | 0.688 | **1.000** | 0.875 | +7/−0，p=0.008 |
| housing → plate | hard_plate (12) | 0.694 | 0.667 | 0.958 | +3/−4，p=0.77 |

**跨族迁移是不对称的**：
- plate 的经验（凹槽/圆角凹角圆柱、通孔顺序、体积核算）迁移到 housing 上很强（16/16，甚至高于同族适应 0.875）；
- housing 的经验（stock → pocket → fillet → bores 的顺序）迁移到 plate 上没有收益（0.667 vs 0.694）；
- 说明可迁移性取决于源族 Playbook 编码的机制是否为目标族所需要，而不是适应样本量本身。
- 限制：每个方向仅 1 次，n=16/12，只能作方向性证据。

## 7. 失败类型分析（干净适应组 2 次重复 / 参考组 3 次重复累计）

| 组 | runtime_error | syntax_error | dimension_mismatch | roundtrip | 合计失败 |
|---|---|---|---|---|---|
| B0 | 16 | 7 | 2 | 1 | 26 |
| B1 | 11 | 11 | 6 | 0 | 28 |
| B2 | 24 | 5 | 5 | 0 | 34 |
| B3 | 7 | 2 | 4 | 0 | 13 |
| **B4** | **0** | **3** | **2** | **0** | **5** |
| A2 | 3 | 3 | 1 (+1 constraint) | 0 | 8 |
| A3 | 0 | 1 | 3 | 0 | 4 |

- B4 不再出现 runtime_error（B0 有 16 条），说明几何证据最能纠正执行/建模错误；
- B3 的失败仍以 runtime_error（7）与 dimension_mismatch（4）为主；
- B2 的 runtime_error 最多（24）：被误导的规则导致无效建模；
- 注意 B4 仍有 3 条 syntax_error、2 条 dimension_mismatch —— 证据不能保证尺寸正确。

## 8. 成本（干净适应组 2 次重复 / 参考组 3 次重复；不含适应阶段）

| 组 | LLM 调用（评测） | prompt tokens | completion tokens | 合计 tokens |
|---|---|---|---|---|
| B0 | 84 | 141,255 | 779,964 | 921,219 |
| B1 | 84 | 187,371 | 831,275 | 1,018,646 |
| B2 | 84 | 199,131 | 759,242 | 958,373 |
| B3 | 56 | 395,954 | 317,364 | 713,318 |
| B4 | 56 | 391,754 | 289,706 | 681,460 |
| A2 | 56 | 408,834 | 284,217 | 693,051 |
| A3 | 56 | 398,222 | 155,564 | 553,786 |

评测阶段 B4 的上下文更长（含 33 条 Playbook），但生成的程序更短、几乎不重试，总 token 少于 B0/B1/B2。
（适应阶段另有 20 任务 × 每任务若干次调用，未计入此表。）

## 8.5 数据问题与修复记录（2026-12-15/16）

初始适应集（`hard2_train[:10]`）与 28 条测试集重叠 5 条，且旧 B3/B4 结果因此不可引用。
处理方式：

1. 建立 **20 条干净适应集**（plate 10 / housing 10，与测试集零重叠，断言检查）；
2. 重跑 B3/B4/A2/A3 × 2 次重复（`results/experiment_clean20/`），本文件第 4/5/7/8 节已全部换成干净结果；
3. B0/B1/B2 不涉及适应，沿用其 3 次重复的参考运行（已复制到 `results/clean_main/`）；
4. 旧的 10 条适应集结果（`results/experiment_v3/`、`results/ablations_v3/` 等 28 个目录）已于 2026-12-16 清理，不随结果保留。

另外两个判分/指标问题也已修复：按轴线合并圆柱面 + 表面积守卫（避免等价构造被误判）；
`graded_correct` 统一为「执行成功 ∧ 约束通过」（避免 STEP 往返无效被算通过）。

## 9. 有效性威胁

1. **单一模型与预算**：所有结论基于 `deepseek-flash` + thinking=high + 16k；实测同一批任务在 8k 下
   B0 只有 0.5 左右，难度随预算变化，因此结论不能直接外推到其他预算；
2. **样本规模**：28 条任务 × 3 次重复；观测非独立（任务 × 重复），p 值只作描述性证据；
   逐次重复的方差很大（B0 0.571–0.857，B4 0.821–0.964），单个 run 的结论不可靠；
3. **判分是必要不充分**：约束检查通过不代表唯一正确（等价特征组合可能通过）；我们补了面积与
   轴线合并以消除已知误判，但未做几何相似度（Level 4）；
4. **适应集很小**（10 条），curation 机制的优势被低估（A3 只差 0.053）；
5. **外部数据未进入主结果**：Text-to-CadQuery 派生数据（CC BY-NC-SA）因预算与许可原因只作探针；
6. **Playbook 由模型生成**：`non_parametric_rate ≈ 0–4.5%`，仍有少量条目携带近似常数。

## 10. 复现命令

```powershell
$py = "C:\ProgramData\anaconda3\envs\cad_agent\python.exe"

# 1) 生成候选任务（两批）
& $py scripts\generate_tasks.py --out .scratch --name hard2 --count 60 --seed 73 `
    --families hard_plate,hard_housing --styles standard
& $py scripts\generate_tasks.py --out .scratch --name hard3 --count 40 --seed 97 `
    --families hard_plate,hard_housing --styles standard

# 2) 同预算校准（16k，3 次）
& $py scripts\filter_tasks.py --input .scratch\hard60.jsonl --out .scratch\screen_hard60 `
    --name hard60 --attempts 3 --max-tokens 16384 --keep-min 0.32 --keep-max 0.68
& $py scripts\filter_tasks.py --input .scratch\hard40_new.jsonl --out .scratch\screen_hard40 `
    --name hard40 --attempts 3 --max-tokens 16384 --keep-min 0.32 --keep-max 0.68

# 3) 干净适应组（20 条干净适应集，2 次重复）
& $py scripts\run_experiment.py --out results\experiment_clean20 --groups B3,B4,A2,A3 `
    --repeats 2 --limit 28 --test-config data\curated\hard30_config.json `
    --test-task-name curated_hard30 --adapt-config data\curated\hard_adapt20_config.json --max-tokens 16384
#    B0/B1/B2 不需要适应：同样命令用 --groups B0,B1,B2 --repeats 3；
#    论文表使用的汇编目录 results\clean_main / clean_ablations 是把这些 eval 目录复制汇总后
#    用 scripts\recompute_metrics.py 重算得到。

# 4) 结果表
& $py scripts\build_results.py --out results\clean_main `
    --title "B0-B4 on 28 tasks" --test-config data\curated\hard30_config.json --write docs\RESULTS.md
& $py scripts\build_ablation.py --main results\clean_main --ablations results\clean_ablations `
    --test-config data\curated\hard30_config.json --write docs\RESULTS_ABLATION.md
```

## 11. 待补

- 干净适应组的第 3 次重复（稳健性）；
- 扩适应集（20→40 条）或扩测试集（28→40 条）看 A2/A3 是否会显著；
- （已完成）跨族实验使用干净适应集重跑（`docs/RESULTS_XFAM.md`）；
- 若审稿需要，补 B1/B2 于同一 28 条集（已有：B1 0.679、B2 0.482，各 2 次）；
- Level 4 几何相似度（Chamfer/Hausdorff）作为补充判分。
