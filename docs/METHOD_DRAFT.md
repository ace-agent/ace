# 方法章节初稿（Method draft）

> 状态：草稿。所有接口与数字均来自代码与产物（`cadkit/`、`eval/cad/`、`scripts/`）。
> 最后更新：2026-12-15。

## 1. 总体架构

ACE4CAD 保留官方 ACE 的三角色循环（Generator → Reflector → Curator）与 Playbook/Delta 机制，
在其上增加三层 CAD 专属组件：

```
任务 instruction
      │
      ▼
Generator (deepseek-flash, thinking=high, 16k)
      │  CadQuery 程序
      ▼
cadkit 执行器（子进程 + AST 白名单 + 超时）
      │  program.py / model.step / execution.json / geometry_report.json
      ▼
cadkit 判分（Level 0–3，构造不变）
      │  通过 → 结束；失败 → 证据报告
      ▼                              ┌─────────────────────────────┐
证据 brief（evidence_refs 可引用）───▶│ Reflector（几何证据驱动反思）│
                                      └─────────────┬───────────────┘
                                                    │ observations / lessons / delta
                                                    ▼
                                      ┌─────────────────────────────┐
                                      │ Curator（CAD Playbook 整理） │
                                      │ 证据校验 · 参数化 · 去重      │
                                      │ 晋升 · 淘汰 · 剪枝 · 审计     │
                                      └─────────────┬───────────────┘
                                                    ▼
                        CAD Playbook（9 个分节，官方行格式）
                        + sidecar 元数据 + 审计日志
```

模块分工：

| 层 | 位置 | 职责 |
|---|---|---|
| 几何内核层 | `cadkit/` | 只做确定性几何：执行、检查、特征派生、证据 brief |
| 领域适配层 | `eval/cad/` | CAD prompt、数据处理器、反思、Playbook、Curator、基线、指标 |
| 实验编排层 | `scripts/` | 任务生成/导入/筛选/消融/实验矩阵/结果表生成 |
| 对 ACE 核心的改动 | `ace/`、`llm.py` | 仅 4 处钩子 + 可注入参数，默认行为逐字回退 |

## 2. 执行与判分

### 2.1 沙箱执行

- 程序在**独立子进程**中运行，AST 白名单只允许 `import cadquery as cq`、`result = ...`、
  字面量、算术与属性访问；
- 子进程设置 `USERPROFILE`（Windows 下 OCCT 展开 `~` 会崩溃）、工作目录 `.resolve()`、
  超时 120 s；
- `cq.exporters.export` 失败不抛异常 → 校验文件存在且非空；
- 执行缓存按 `(program_hash, task_id)` 命中，避免同一程序被反复执行（实测 `answer_is_correct`
  在一次评测里会被调用 ≥2 次）。

四个产物：`program.py`、`model.step`、`execution.json`（状态、异常、round-trip）、
`geometry_report.json`（形状、拓扑、约束检查）。

### 2.2 判分层级

| 层级 | 检查项 | 容差 |
|---|---|---|
| L0 | 可执行、STEP 可读回、单实体、BRep 有效 | 布尔 |
| L1 | 包围盒 X/Y/Z | 0.01 mm |
| L2 | 体积；**表面积** | 体积 1e-3；面积 1e-5 |
| L3 | 孔（数量/直径/位置/通盲）、凹槽深度、壁厚、圆柱轴线数 | 位置 0.05 mm，直径 0.05 mm，壁厚 0.05 mm |

**两个构造不变性决定**（都有回归测试）：

1. **按轴线合并圆柱面**：同一个孔可能因布尔构造不同被 OCCT 拆成两个半圆柱面，
   按面计数会把 1 个孔算成 2 个。`features.hole_entries()` 按「轴线 + 半径」合并，
   判分只看合并后的孔。
2. **表面积代替面数**：面数/边数随构造方式变化，面积是几何不变量。
   0.01 mm 倒角不改变体积但改变面积 → 旧 `topology.faces` 会被误伤，现在由 `area` 抓住。

这两个决定来自一次真实的误判：B4 把槽和孔画在同一个 cutter 里的等价构造被判错
（体积误差 1e-6）。修复后等价构造通过、倒角仍被抓。

## 3. 几何证据驱动的反思（Geometry-Grounded Reflection）

### 3.1 证据 brief

Reflector 唯一能看到的几何输入是 `cadkit.evidence.build_reflection_brief()` 生成的紧凑 JSON：

- **确定性**：同一报告 → 同一 brief；
- **忠实**：每个值都从报告复制，不重新推导；
- **可引用**：每个字段带稳定的 `evidence_ref`，例如
  `execution.status`、`execution.failure_type`、`execution.exception_type`、
  `execution.exception_message`、`execution.roundtrip_passed`、
  `expected.solid_count`、`expected.bbox_size`、`expected.volume`、
  `topology.faces_by_surface_type`、`topology.cylinder_count`；
- **有界**：圆柱面截断到 5 个、异常消息截断到 300 字符、浮点取整。

官方 ACE 的 `environment_feedback` 只传一句话（通过/未通过）。ACE4CAD 在 4 处调用点改为
`utils.build_environment_feedback` 钩子：当 `feedback_mode=evidence` 时传 brief，
`feedback_mode=text` 时逐字回退为官方句子（B3 对照）。

### 3.2 Reflector 输出与校验

Reflector 返回结构化 JSON：`observations`（每条带 `evidence_ref`）、`lessons`（`content` +
`applicability` + `evidence_refs`）、`recommended_delta`（`section` + `content`，最多 2 条）。

`reflection.validate_reflection()` 的硬规则：

- **引用必须存在**：`evidence_ref` / `evidence_refs` 不在 brief 的集合里 → **丢弃该条**
  （而不是保留无依据的经验）；
- `recommended_delta` 的 section 必须在当前 Playbook 的分节集合内；
- 一次最多 2 条 delta（限制噪声注入）；
- 无 evidence 可用时（brief 缺失）跳过引用校验，但保留条文仍要过参数化检查。

**与 B3 的差异**：B3 只拿到官方一句话（"程序未通过约束检查"），Reflector 只能凭已有知识猜测；
B4 拿到"体积差 1.2%、圆柱面 6 个（期望 4 个）、异常消息 `'Workplane' object has no attribute
'cutThroughAll'`"这类可核对的事实，因此能区分"API 误用"与"几何错误"。

## 4. CAD Playbook 与 Curator

### 4.1 分节

9 个 CAD 分节（沿用官方行格式 `**[id] helpful=N harmful=M :: content**`，行格式一字不改）：

`CAD_DESIGN_RULES`、`CAD_MODELING_RECIPES`、`CAD_FEATURE_STRATEGIES`、
`CAD_SELECTION_STRATEGIES`、`CAD_FAILURE_PATTERNS`、`CAD_RECOVERY_STRATEGIES`、
`CAD_KERNEL_KNOWLEDGE`、`CAD_VALIDATION_RULES`、`CAD_CASE_MEMORY`。

每节默认上限 40 条。分节 slug ≥3 字母（如 `CAD_FEATURE_STRATEGIES → cfs`），否则上游正则抽不到 id。

### 4.2 sidecar 元数据（不改官方文件格式）

每条经验在 `playbook_meta.jsonl` 里有结构化记录：

| 字段 | 含义 |
|---|---|
| `id` / `section` / `type` | 标识与所属分节 |
| `status` | `candidate` / `stable` |
| `helpful` / `harmful` | 来自官方行的计数 |
| `applicability` | `{origin, axes, features, units, notes}`（任务适用性） |
| `evidence` | 来源证据引用（`evidence_refs`） |
| `task_ids` | 贡献过该条的任务 |
| `parametric` | 是否参数化（见 4.3） |

`playbook_audit.jsonl` 记录每次 add / dedup / promote / retire / prune 的动作。

### 4.3 整理机制

| 机制 | 规则 |
|---|---|
| **参数化检测** | 内容里的数字若与当前任务具体数值重合（且不是通用小整数）→ 判为任务特化；`has_parameter_word` 识别参数化措辞（"with length L"）。非参数化率是论文报告的指标 |
| **去重** | Jaccard(token) ≥ 0.85 视为重复 |
| **晋升** | 在 ≥2 个任务上被确认有帮助 → `candidate → stable`；`harmful` 计数 - helpful ≥ 2 → 淘汰 |
| **剪枝** | 每节超过 40 条时按 (helpful - harmful) 排序保留；每轮结束都执行 |
| **审计** | 所有动作写 `playbook_audit.jsonl` |

A2（去掉 applicability）与 A3（关掉去重/晋升/淘汰/剪枝）通过构造参数开关，不复制代码。

## 5. 对照组与消融

| 组 | 记忆 | 反思 | 反馈 | 说明 |
|---|---|---|---|---|
| B0 | 无 | 无 | – | 下界 |
| B1 | 静态 9 条手写规则 | 无 | – | 固定知识 |
| B2 | 检索 5 条真实笔记快照 | 无 | – | 检索但不验证 |
| B3 | ACE Playbook | 有 | 官方一句话 | ACE 原版 |
| B4 | CAD Playbook + sidecar | 有 | 几何证据 brief | 方法 |
| A2 | 同 B4 | 有 | 证据 | 去 applicability |
| A3 | 同 B4 | 有 | 证据 | 去整理机制 |
| A4 | 同 B4 | 有 | 证据 | 只用执行成功判分（代码支持，未跑） |

所有组共用唯一入口 `eval.cad.run`，差异只由 CLI 开关决定并写入 `run_config.json`，
可用 diff 自证。

## 6. 难度校准协议

因为"难度随模型与 token 预算变化"（实测同一批任务在 8k 下 B0≈0.5、16k 下≈0.9），
校准必须与实验同预算：

1. 候选任务用 B0 在实验预算下跑 **3 次**；
2. 保留通过率 ∈ [1/3, 2/3]；
3. 撞 token 上限（`max_tokens`）判 `infeasible_budget` 剔除；
4. 任务与参考程序存 `generator_params`，可由 seed+params 完全重建。

## 7. 实验编排与可复现性

| 脚本 | 作用 |
|---|---|
| `scripts/generate_tasks.py` | 15 个族模板 × 参数采样 × 3 种指令风格；参考程序由模板生成、GT 内核测量 |
| `scripts/import_external_tasks.py` | 外部数据（Text-to-CadQuery，m 单位）→ 我们的任务格式（沙箱执行、派生约束） |
| `scripts/filter_tasks.py` | G1–G4b 门（文本一致性、去重、可解性、预算可行性） |
| `scripts/run_experiment.py` | B0–B4 + A2–A4 矩阵；`--resume`/`--dry-run`/`--adapt-config` |
| `scripts/build_results.py` | 从实验目录生成 `RESULTS.md`（均值±std、逐任务矩阵、按族、符号检验） |
| `scripts/demo_closed_loop.py` | 端到端闭环演示 |
| `scripts/build_seed_tasks.py` | 36 条合成任务（15 族，回归集） |

## 8. 工程细节（踩过的坑，值得写进复现说明）

1. `cq.exporters.export` 失败**不抛异常** → 必须校验产物文件；
2. `TopExp_Explorer` 计边会翻倍 → 用 `TopExp.MapShapes_s` + `TopTools_IndexedMapOfShape`；
3. 子进程必须设 `USERPROFILE`，否则 OCCT 展开 `~` 崩溃；
4. `execute_program` 的 workdir 必须 `.resolve()`，否则子进程二次解析导致产物写错目录；
5. Windows 控制台 GBK：入口把 stdout/stderr 重配 UTF-8；
6. ACE 写 playbook 用平台默认编码（GBK），含 `π` 时 UTF-8 读取会崩 → 读取加编码回退、
   ACE 写入改 UTF-8；
7. Playbook 行格式保持官方样式，CAD 元数据走 sidecar，绝不改行格式。

## 9. 局限

1. 单一模型/预算；2. 判分是必要不充分（未做 Level 4 相似度）；3. 适应集小（10 条）；
4. 外部数据未进入主结果；5. 反思与整理均依赖 LLM，仍可能有少量任务特化条目
（`non_parametric_rate` 0–4.5%）。

## 10. 待补

- 方法图（可用 ASCII/手绘替换上面的流程）；
- 若干伪代码块（Reflector 输出 schema、Curator 规则表已在文中）；
- A4（执行状态判分）对照；
- 成本实验（不同 budget 下的通过率曲线）。
