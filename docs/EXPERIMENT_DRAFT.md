# 实验章节初稿（Experiment draft）

> 状态：草稿，数字全部来自 `results/` 产物（`metrics.json` / `cad_execution_summary.json`），
> 由 `scripts/build_results.py` 生成 `docs/RESULTS*.md`；本文件只做组织与解释。
> 最后更新：2026-12-13。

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

## 4. 主结果（28 条 × 2 次重复）

| 组 | 约束满足率 | 执行成功率 | housing | plate |
|---|---|---|---|---|
| B0 | 0.607 ± 0.051 | 0.643 | 20/32 | 14/24 |
| B1 | 0.679 ± 0.051 | 0.768 | 23/32 | 15/24 |
| B2 | 0.482 ± 0.025 | 0.536 | 16/32 | 11/24 |
| B3 | 0.679 ± 0.151 | 0.804 | 22/32 | 16/24 |
| **B4** | **0.946 ± 0.025** | **0.964** | **30/32** | **23/24** |

配对比较（任务 × 重复，56 个观测；单侧符号检验）：

| 比较 | 修好 | 弄坏 | p |
|---|---|---|---|
| B0 → B1 | 16 | 12 | 0.286 |
| B0 → B2 | 10 | 17 | 0.061（**变差**） |
| B1 → B2 | 10 | 21 | 0.035（**变差**） |
| B0 → B3 | 16 | 12 | 0.286 |
| **B3 → B4** | **17** | **2** | **0.00036** |
| **B0 → B4** | **19** | **0** | **< 1e-5** |

要点：

1. **固定知识不够**：B1（手写规则）与 B3 同分（0.679），对 B0 无显著优势；
2. **未经验证的检索会帮倒忙**：B2（0.482）低于 B0，且显著低于 B1（p=0.035）——
   把过往经验直接塞进上下文而不检查适用性，会让模型误用规则；
3. **只有 B4 把失败率压下去且零回归**：19 修好 / 0 弄坏；
4. **B3 的方差最大**（±0.151）：16 修好 / 12 弄坏，纯文本反思既会修也会毁。

## 5. 消融（28 条 × 2 次重复）

| 组 | 约束满足率 | 相对 B4 | 修好/弄坏 | p |
|---|---|---|---|---|
| B4 | 0.946 | – | – | – |
| A2（去 applicability） | 0.839 | −0.107 | 8/2 | 0.055 |
| A3（去整理机制） | 0.893 | −0.053 | 6/3 | 0.254 |

- **applicability 是检索精度的关键**：它让"这条经验适用于什么任务"可被匹配；去掉后 model 会取到
  不适用的条目，这正是 B2 变差的机制；
- **整理机制在 10 条适应样本下压力很小**，贡献主要体现在 plate 族（19/24 vs 23/24）；
- 两个消融仍远高于 B3（0.679）→ **主要贡献是"证据驱动 + 可更新的手册"，而非整理启发式**。

## 6. 跨族迁移（单次）

| 方向 | B0 | B4（跨族） | B4（同族，参考） |
|---|---|---|---|
| plate → housing | 0.688 | 0.875（7/8） | 1.000（16/16） |
| housing → plate | 0.571 | 0.857（6/7） | 0.929（13/14） |

两个方向都高于 B0，但低于同族适应 → 经验中既有可跨族复用的部分（操作顺序、体积核算、
约束语义解释），也有族内特定部分（孔/圆角交互条件）。

## 7. 失败类型分析（2 次重复累计）

| 组 | runtime_error | syntax_error | dimension_mismatch | 合计失败 |
|---|---|---|---|---|
| B0 | 15 | 5 | 2 | 22 |
| B1 | 9 | 4 | 5 | 18 |
| B2 | 23 | 3 | 3 | 29 |
| B3 | 10 | 1 | 7 | 18 |
| **B4** | **1** | **1** | **1** | **3** |

- **B4 几乎消灭了 runtime_error**（15 → 1）：执行失败（刀具未穿透、布尔无效、API 误用）
  正是几何报告最能直接定位的一类；
- **B3 把 runtime 错误换成了 dimension_mismatch**（7 条）：文本反思能说清"要穿透"，
  但说不清"孔位/深度是多少"，于是模型把程序写通了、尺寸却错——**这正是几何证据的用武之地**；
- B2 的 runtime_error 最多（23）：被误导的规则导致无效建模。

## 8. 成本

| 组 | LLM 调用 | prompt tokens | completion tokens | 合计 tokens |
|---|---|---|---|---|
| B0 | 56 | 94,170 | 546,345 | 640,515 |
| B1 | 56 | 124,914 | 504,011 | 628,925 |
| B2 | 56 | 132,754 | 502,551 | 635,305 |
| B3 | 56 | 301,790 | 393,279 | 695,069 |
| B4 | 56 | 274,658 | 311,798 | 586,456 |

**B4 的总 token 消耗最低**（比 B0 少 8.4%）：上下文更长（含 playbook），但模型生成的程序更短、
更少重试。这一取舍应在论文中明说。

## 9. 有效性威胁

1. **单一模型与预算**：所有结论基于 `deepseek-flash` + thinking=high + 16k；实测同一批任务在 8k 下
   B0 只有 0.5 左右，难度随预算变化，因此结论不能直接外推到其他预算；
2. **样本规模**：28 条任务 × 2 次重复；观测非独立（任务 × 重复），p 值只作描述性证据；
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

# 3) 五组对照 + 消融
& $py scripts\run_experiment.py --out results\experiment_v3 --groups B0,B1,B2,B3,B4 `
    --repeats 2 --limit 28 --test-config data\curated\hard30_config.json `
    --test-task-name curated_hard30 --adapt-config .scratch\hard_adapt_config.json --max-tokens 16384
& $py scripts\run_experiment.py --out results\ablations_v3 --groups A2,A3 `
    --repeats 2 --limit 28 --test-config data\curated\hard30_config.json `
    --test-task-name curated_hard30 --adapt-config .scratch\hard_adapt_config.json --max-tokens 16384

# 4) 结果表
& $py scripts\build_results.py --out results\experiment_v3 `
    --title "B0-B4 on 28 tasks" --test-config data\curated\hard30_config.json --write docs\RESULTS.md
```

## 11. 待补

- B4 第 3 次重复（稳健性）；
- A2/A3 各补一次重复（把 p=0.055 做稳）；
- 若审稿需要，补 B1/B2 于同一 28 条集（已有：B1 0.679、B2 0.482，各 2 次）；
- Level 4 几何相似度（Chamfer/Hausdorff）作为补充判分。
