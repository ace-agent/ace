# 进度记录（PROGRESS）

> 每阶段完成后更新：完成项 / 文件变更 / 测试结果 / 问题 / 下一步。
> 计划书见 `docs/ACE4CAD_CAD领域适配科研计划书.md`，代码地图见 `docs/ACE_CODEBASE_MAP.md`，环境见 `docs/BASELINE.md`。

---

## Phase 0 — 仓库盘点与基线保护 ✅ 完成（2026-12-10）

### 完成项

1. **Git 盘点**：`origin` = 自己的 fork（SSH），`upstream` 未配置，HEAD = `82709de`，工作区干净（仅 `docs/` 未跟踪）。
2. **分支**：从 `main` 新建 `feature/cad-mvp`，作为 CAD 适配开发分支；基线 commit 可回滚。
3. **代码地图**：真实调用链、数据契约、Playbook 格式、CAD 接入点已写入 `docs/ACE_CODEBASE_MAP.md`。
4. **环境与依赖**：conda `cad_agent`（Python 3.11.18 / cadquery 2.8.0 / cadquery-ocp 7.9.3.1.1）实测可用，见 `docs/BASELINE.md`。
5. **CadQuery/OCP 冒烟**：box / fillet / hole 的构建、体积/面积/包围盒、面/边类型、圆柱半径、BRepCheck 有效性、STEP round-trip 全部验证通过。
6. **计划书修订**：修正 §3.1 的仓库结构（实际为 `eval/<task>/`，并新增 `ace_batch.py`）；补充本地实测环境与集成约束。

### 关键发现（影响后续设计）

| # | 发现 | 影响 |
|---|---|---|
| 1 | `answer_is_correct` 对同一样本被调用 2 次以上（`evaluate_test_set` + `evaluate_accuracy` 聚合） | CAD 版必须做执行结果缓存，否则重复跑几何 |
| 2 | `environment_feedback` 在 `ace/ace.py:515,560` 与 `ace/ace_batch.py:535,579` 写死为固定句子 | Geometry-Grounded Reflection 需要一处向后兼容的最小钩子 |
| 3 | `utils.extract_answer` 只取 `final_answer` 并 `str()` 化 | CAD Generator 的 `final_answer` 必须是字符串（放 CadQuery 源码），不能嵌套 JSON |
| 4 | Generator 抽取 bullet id 的正则是 `\[([a-z]{3,}-\d{5})\]` | CAD 分节名必须让 slug ≥3 字母，否则 helpful/harmful 机制失效（`design_rules`→`dr` 会失效） |
| 5 | `cq.exporters.export()` 失败不抛异常 | Validator 的 Level 0 必须检查文件存在/大小/可重导入 |
| 6 | 空 `Workplane.val()` 返回 `Vector`；`val()` 类型在 Solid/Compound 间变化 | 空形状与实体数判定必须走 `objects`/`solids()` |
| 7 | `TopExp_Explorer` 计边会翻倍 | 拓扑计数必须走 `TopExp.MapShapes_s` |
| 8 | 无 `.env`、无 API key | 官方示例跑通被阻塞；不阻塞 Phase 1 |

### 文件变更

- 新增 `docs/ACE_CODEBASE_MAP.md`
- 新增 `docs/BASELINE.md`
- 新增 `docs/PHASE1_PLAN.md`
- 新增 `docs/PROGRESS.md`（本文件）
- 修改 `docs/ACE4CAD_CAD领域适配科研计划书.md`（结构修正 + 实测环境/集成约束）
- 未提交 `main`，仅新建本地分支 `feature/cad-mvp`

### 测试结果

| 检查 | 结果 |
|---|---|
| `import ace`（cad_agent） | ✅ 成功（有 sentence-transformers/faiss 缺失警告，功能不受影响） |
| `import cadquery` / `import OCP` | ✅ 2.8.0 / 7.9.3.1 |
| BRepCheck / BRepGProp / Bnd_Box / BRepAdaptor_* | ✅ 全部可用 |
| STEP 导出→导入（box/fillet/hole） | ✅ 体积相对误差 ~1e-16 |
| 官方 finance 示例 | ⛔ 阻塞：无 API key |
| `pytest tests/cad` | ⏳ 待 Phase 1 创建 |

---

## Phase 1 — 独立 CAD 几何验证原型 ✅ 完成（2026-12-10）

计划见 `docs/PHASE1_PLAN.md`。**不接 ACE、不调用 LLM、不需要 API key。**

### 交付物

| 文件 | 作用 |
|---|---|
| `cadkit/__init__.py` | 包入口，导出 `inspect_workplane/inspect_shape/inspect/kernels/coerce_shape` |
| `cadkit/geometry_inspector.py` | Level 1–2：BRepCheck 有效性、Solid/Shell/Face/Edge/Vertex 计数、体积/面积/质心、包围盒、面/边类型直方图、圆柱面半径与轴向 |
| `cadkit/step_io.py` | STEP 导出（显式校验文件存在/大小）、导入、round-trip 一致性比较 |
| `cadkit/validator.py` | 报告 × 约束规格 → 逐项 check（非空、有效、实体数、包围盒、体积相对误差） |
| `cadkit/evidence.py` | 报告 schema `0.1.0`、浮点归一化、JSON 序列化/读回 |
| `tests/cad/conftest.py` | 把临时目录固定到仓库内 `.scratch/`（规避沙箱写权限问题） |
| `tests/cad/test_geometry_inspector.py` | 11 个用例 |
| `tests/cad/test_step_io.py` | 8 个用例 |
| `tests/cad/test_validator.py` | 14 个用例 |

### 测试结果

```
python -m pytest tests/cad -q   →   33 passed in 1.48s
```

覆盖：普通长方体、圆角（Compound 包装 + 体积变化）、通孔（圆柱半径由内核给出）、双实体、空 Workplane、圆角失败抛异常、STEP round-trip（box/fillet/hole，体积相对误差 < 1e-6）、导出失败必须返回 `success=False`、重复检查结果逐字节一致、非法输入拒绝、约束检查的容差边界、报告序列化稳定性。

### 实施中的两处说明

1. **`cadkit/` 与计划草案的差异**：按计划书 §4 的调整，几何核心放在独立的 `cadkit/`（零 LLM 依赖），ACE 适配层留到 Phase 2/3 的 `eval/cad/`。
2. **导出失败的测试方式**：无法稳定复现「目录不可写」的沙箱场景，改为让目标路径的父级是一个普通文件（跨平台确定失败），验证 `export_step` 返回 `success=False` 而不是静默成功。

### 同时完成

- **LLM provider 选型**：确定用 `openai` 包 + DeepSeek 的 OpenAI 兼容端点。`utils.initialize_clients` 新增 `deepseek` 分支（`DEEPSEEK_API_KEY`，可选 `DEEPSEEK_BASE_URL`），`.env.example` 增加对应模板。**仍需提供 key 才能跑 Phase 0 的官方示例和 Phase 3+。**

---

## Phase 2 — CAD Task Schema 与 Executor ✅ 完成（2026-12-10）

### 交付物

| 文件 | 作用 |
|---|---|
| `cadkit/task_schema.py` | `CadTask`（task_id/instruction/units/coordinate_system/constraints/tolerances/reference_model/output_format/metadata）、严格校验、`to_sample()` 映射到 ACE 的 `{context,question,target}`、`parse_target()` |
| `cadkit/sandbox.py` | AST 白名单（仅 `cadquery`/`math`；禁 `open/eval/exec/__import__`、禁 dunder 属性）、隔绝子进程环境、超时与输出截断 |
| `cadkit/runner.py` | 子进程内的受信入口：`exec` 程序 → 取 `result` → 导出 STEP → 检查几何 → round-trip → 写 `runner_result.json` |
| `cadkit/executor.py` | 编排：静态检查 → 写 `program.py`/`task.json` → 起子进程 → 父进程**评分**（信任边界）→ 写 `execution.json` + `geometry_report.json` |
| `examples/cad/tasks/*.json` | 4 个示例任务（box / fillet / hole / fillet+hole） |
| `examples/cad/programs/*.py` | 4 个参考程序（与任务一一对应） |
| `examples/cad/demo_executor.py` | 无 LLM 的端到端演示，全部通过才返回 0 |
| `configs/llm/deepseek_flash_high.json` | 三角色统一 `deepseek-flash` + `thinking=enabled` + `reasoning_effort=high` + `temperature=0` + `max_tokens=8192` |
| `tests/cad/test_task_schema.py`、`test_sandbox.py`、`test_executor.py`、`test_examples.py` | 新增 58 个测试 |

### 测试结果

```
python -m pytest tests/cad -q          →  91 passed in 27.10s
python examples/cad/demo_executor.py   →  examples run: 4 | failed: 0
```

覆盖：任务校验（缺字段/未知字段/单位/容差/输出格式）、ACE 样本契约、JSONL/数组/单对象加载、policy 拒绝（import/call/dunder/超长/语法错）、子进程隔离环境、成功执行、round-trip、`output_format=none`、`dimension_mismatch`/`unexpected_solid_count`/`kernel_operation_failed`/`runtime_error`/`timeout`/`no_result`/`invalid_result`/`step_export_failure` 分类、语法错与违规代码**不启动子进程**、两次运行结果一致、示例任务与配置文件不被改坏。

### 本阶段新增的关键发现

| # | 发现 | 影响 |
|---|---|---|
| 1 | 子进程里 **必须设置 `USERPROFILE`**，否则 CadQuery/OCCT 展开 `~` 时报 `RuntimeError: Could not determine home directory` | `sandbox.build_child_env` 已固定 HOME/TEMP/USERPROFILE 到 run 目录 |
| 2 | 单次 CAD 子进程开销约 **1.8 s**（主要是 `import cadquery`） | CAD 评测的 `test_workers` 必须下调（建议 4），否则并发抢 CPU；也为「每次尝试成本」提供基线 |
| 3 | **圆柱面半径不足以识别孔**：`fillet r=3` 与 `hole d=6` 的圆柱面半径都是 3.0 mm（fillet+hole 件有 5 个 r=3 圆柱面） | 孔位/孔径约束必须结合轴向、面范围与邻接关系；已记入 `docs/PHASE3_PLAN.md` §7 |
| 4 | Windows 下 `subprocess.run(timeout=...)` 能可靠杀掉死循环子进程（实测 2.0 s） | 超时分类可用，无需额外 job object |
| 5 | `cq.Workplane.val()` 在 `hole()` 后仍可能是 Compound，导出 STEP 时传 Workplane 比传裸 `TopoDS` 更稳 | `runner._exportable` 优先传原始 Workplane |

### 变更文件

- 新增 `cadkit/{task_schema,sandbox,runner,executor}.py`
- 修改 `cadkit/{__init__.py,step_io.py,validator.py}`（版本 0.2.0、`compare_reports` 公开、`shape_not_null` 检查改为可读字符串）
- 新增 `configs/llm/deepseek_flash_high.json`、`examples/cad/**`
- 新增 `tests/cad/{test_task_schema,test_sandbox,test_executor,test_examples}.py`

---

## Phase 3 — 接入 Generator ✅ 完成（2026-12-11）

### 交付物

| 文件 | 作用 |
|---|---|
| `llm.py` | `timed_llm_call` 新增 `temperature` / `extra_body` 参数，并写入调用日志 |
| `ace/core/{generator,reflector,curator}.py` | 新增 `temperature` / `extra_body`；Generator 支持 `prompt_template`，Reflector 支持 `prompt_template` / `prompt_template_no_gt` |
| `ace/ace.py`、`ace/ace_batch.py` | `ACE.__init__` 支持注入 `generator` / `reflector` / `curator` 实例，并把 `temperature` / `extra_body` 写入 `run_config.json` |
| `eval/cad/prompts/cad_generator.py` | CAD Generator prompt（4 个位置字段与官方一致；硬约束与 `cadkit.sandbox` 对齐） |
| `eval/cad/data_processor.py` | 三方法 + `(program, target)` 结果缓存 + 证据留存 + 统计/汇总 |
| `eval/cad/run.py` | CAD 任务入口：读 LLM profile、注入 CAD Generator、`test_workers=4`、`--limit` 冒烟、finally 写汇总 |
| `scripts/build_seed_tasks.py` | 用参考程序在内核里跑出 GT，生成 12 条种子任务（6/3/3） |
| `eval/cad/data/*.jsonl`、`cad_config.json` | 种子数据集与配置 |
| `tests/cad/{test_data_processor,test_run_wiring}.py` | 新增 20 个测试 |

### 测试与实跑结果

| 项目 | 结果 |
|---|---|
| `pytest tests/cad` | **112 passed in 52.43s** |
| `eval_only`（test 前 2 条） | accuracy 0.5（1/2）：一条成功、一条 `kernel_operation_failed` |
| `offline`（每 split 前 2 条，1 epoch） | 初始 1.0 / 最终 1.0；6 次执行全部 `success` |
| 官方 `eval.finance.run --help`、`eval.mind2web` 导入 | 未受影响 |

### 冒烟中观察到的真实行为（对论文有用）

1. **同一任务存在多个有效程序**：`cad-seed-011` 的参考解用 `hole(6)`，模型用 `circle(3).cutThruAll()`，几何等价、评分通过 → 说明不能只比对源码。
2. **真实内核失败**：`cad-seed-010`（槽）模型用 `box(30,8,20).edges("|Z").fillet(4)` 当槽刀，r=4 等于宽度一半 → `StdFail_NotDone`。这正是 Phase 4 想研究的可诊断失败。
3. **纯文本反思会写入任务特异常数**：Curator 把 `60*40*10=24000`、`25132.741229` 写进 Playbook（见 `docs/PHASE4_PLAN.md` §7）→ Phase 4/6 的核心量化指标之一。
4. `helpful/harmful` 机制正常：跑批后出现 `helpful=0 harmful=1` 的条目。

### 冒烟中修掉的 3 个真实缺陷

| # | 缺陷 | 影响 | 修复 |
|---|---|---|---|
| 1 | `subprocess` 子进程的环境里缺 `USERPROFILE` | CadQuery/OCCT 展开 `~` 直接崩溃 | Phase 2 已修（`build_child_env`） |
| 2 | 官方 `utils.evaluate_test_set` 打印 emoji，中文 Windows 控制台 GBK 编码崩溃 | 跑完 LLM/ CAD 后整个 run 失败 | `eval/cad/run.py` 启动时把 stdout/stderr 重配为 UTF-8（不改官方代码） |
| 3 | `execute_program` 收到**相对** workdir 时，子进程以 workdir 为 cwd 再次解析该相对路径 | 产物写进 `<workdir>/results/...` 嵌套目录，父进程读不到 → 全部 `inner_error` | `workdir = Path(workdir).resolve()`，并加回归测试 |
| 4 | 数据集 `metadata.reference_faces/edges`（oracle）随 context 进入 prompt | Curator 直接学到期望面数（答案泄漏） | 约定 `_` 前缀为私有 metadata，`to_sample()` 过滤；已重建数据集 |

### 变更文件

- 修改：`llm.py`、`ace/ace.py`、`ace/ace_batch.py`、`ace/core/{generator,reflector,curator}.py`、`cadkit/{executor,task_schema}.py`
- 新增：`eval/cad/{run.py,data_processor.py,prompts/cad_generator.py}`、`eval/cad/data/*`、`scripts/build_seed_tasks.py`、`tests/cad/{test_data_processor,test_run_wiring}.py`
- 文档：`docs/PHASE4_PLAN.md`

---

## Phase 4 — 几何证据驱动 Reflector ✅ 完成（2026-12-11）

### 交付物

| 文件 | 作用 |
|---|---|
| `cadkit/evidence.py` | 新增 `build_reflection_brief()`：只保留判定相关字段、每段带稳定 `evidence_ref`、圆柱面截断、异常消息截断（≤1200 tokens 有测试） |
| `utils.py` | 新增 `build_environment_feedback()` 钩子（含异常/空值回退，官方措辞逐字保留） |
| `ace/ace.py`、`ace/ace_batch.py` | 4 处写死的 `environment_feedback` 改为走钩子 |
| `eval/cad/prompts/cad_reflector.py` | CAD Reflector prompt（GT / no-GT 两版）：observations 必须引用证据、hypotheses 标置信度、lessons 必须带 applicability |
| `eval/cad/reflection.py` | JSON 解析、证据校验、丢弃统计、`CadReflector` 包装（fail-open） |
| `eval/cad/data_processor.py` | `build_environment_feedback()`：命中执行缓存，附 `verdict` |
| `eval/cad/run.py` | 注入 `CadReflector`、输出反思质量统计 |
| `tests/cad/test_{reflection_brief,reflection,environment_feedback_hook,ace_reflection_hook}.py` | 新增 39 个测试 |

### 测试与实跑

| 项目 | 结果 |
|---|---|
| `pytest tests/cad` | **151 passed in 59.90s** |
| offline（2 条硬任务：贯穿槽 + 圆角孔） | 初始 1.0 / 最终 1.0；9 次 CAD 执行（8 通过、1 次 `dimension_mismatch`） |
| 反思质量 | 2 次反思、26 条 observation、6 条 lesson、**0 条被丢弃**、`evidence_available=2` |

### 最有价值的一次真实反思（可作为论文示例）

任务：60×40×10 板，贯穿槽 30×8。模型把槽刀从 XY 平面向上拉伸，结果只切掉上半部分（变成盲槽）。

证据 brief 给出：`failed_checks.volume`（期望 21737.345175 / 实际 22868.672588）、`actual.faces=11`、`topology.cylinder_count=2`、`radius=4.0`、`axis_direction=[0,0,-1]`。

Reflector 输出（节选）：

> "…the solid has 11 faces, which matches a blind pocket … rather than a through slot … The generator built the block centred at the origin (z from -5 to +5) but extruded the cutter from the XY plane upward, so the cutter only overlapped the upper half of the plate. The cross-section interpretation was correct; the cutter's extent along Z was not."

并产出可迁移教训：`不要从草图平面单向拉伸切刀（会得到盲槽），应使用 extrude(..., both=True) 或平移切刀`。这正是「几何证据 → 事实 → 假设 → 经验」的完整链路。

### 仍然存在的问题（Phase 5 要解决）

1. **参数化没有自动发生**：Playbook 里仍出现 `23640.0`、`2262.654825 mm^3`、`60x40x10` 等任务特异常数（虽然诊断质量明显提升）。→ Phase 5 用 applicability + 参数化检测处理。
2. **CAD 分节尚未启用**：Curator 仍写入官方 7 个分节；Phase 5 启用 `CAD_*` 分节（slug ≥3 字母）。
3. **本阶段修掉的新缺陷**：Windows PowerShell 写出的 JSON 带 BOM → `json.loads` 失败。已把任务/配置/报告读取统一改为 `utf-8-sig`。

### 变更文件

- 修改：`cadkit/evidence.py`、`utils.py`、`ace/ace.py`、`ace/ace_batch.py`、`eval/cad/{data_processor,run}.py`、`cadkit/task_schema.py`（读取编码）
- 新增：`eval/cad/{reflection.py,prompts/cad_reflector.py}`、`tests/cad/test_{reflection_brief,reflection,environment_feedback_hook,ace_reflection_hook}.py`
- 文档：`docs/PHASE5_PLAN.md`

---

## Phase 5 — CAD Playbook 与 Curator ✅ 完成（2026-12-11）

### 交付物

| 文件 | 作用 |
|---|---|
| `configs/playbooks/cad_seed_initial.txt` | 9 个 `CAD_*` 分节的空模板（slug `cdr/cmr/cfs/css/cfp/crs/ckk/cvr/ccm`，均 ≥3 字母） |
| `eval/cad/playbook.py` | 分节/slug 表、参数化检测、token-Jaccard 去重、sidecar 读写、晋升/淘汰/剪枝、质量报告 |
| `eval/cad/prompts/cad_curator.py` | CAD Curator prompt（9 个白名单分节 + `meta{type,applicability,evidence_refs,confidence}`） |
| `eval/cad/curator.py` | `CadCurator` 包装：官方 `curate()` 之后做 sidecar 写入与确定性清理，失败即回退 |
| `ace/core/curator.py` | 新增 `prompt_template` / `prompt_template_no_gt`（与 Generator/Reflector 一致的注入方式） |
| `eval/cad/run.py` | 默认加载 CAD 模板、注入 `CadCurator`、输出 `playbook_quality.json`（含 sidecar 路径） |
| `tests/cad/test_playbook.py`、`test_cad_curator.py` | 新增 27 个测试 |

### 测试与实跑

| 项目 | 结果 |
|---|---|
| `pytest tests/cad` | **178 passed in 61.71s** |
| offline（2 条硬任务） | 8 次执行全部成功；2 次反思、18 observation、5 lesson、0 丢弃 |
| Playbook | 5 条经验，分布 `CAD_FEATURE_STRATEGIES` 1 / `CAD_KERNEL_KNOWLEDGE` 1 / `CAD_VALIDATION_RULES` 3 |
| 参数化 | `non_parametric_rate = 0.0`（Phase 4 同场景曾写入 `23640.0` 等常数） |
| 证据 | `evidence_coverage_rate = 1.0`，每条带 `task_ids` + `evidence.refs` |
| 完整性 | `orphan_meta_ids = []`、`untracked_bullet_ids = []` |
| Helpful/Harmful 端到端 | `cfs-00001 helpful=1` → 证明 `CAD_*` slug 能被 Generator 正则抽取并被 Reflector 打标 |

### 产出经验样例（可直接进论文）

- `cfs-00001`：贯穿特征要把切刀双向拉伸并超出实体两端，避免共面布尔；执行后校验单实体与面数。
- `ckk-00005`：圆角面与孔壁的圆柱轴可能符号相反，应按半径与轴向绝对值（平行性）分类，不能把符号当镜像证据。
- `cvr-00002`：由「基体体积 − 目标体积」反推切除截面公式（矩形 `w*L` / 长圆 `w*(L−w)+π(w/2)²`），再用拓扑确认。
- `cvr-00003`：圆柱面数量 = 圆角边数 + 通孔数；偏多说明布尔留下碎片面，偏少说明特征被吞。
- `cvr-00004`：含圆角与孔的板件用符号式 `V = XYZ − n_f·r_f²(1−π/4)·Z − n_h·π·r_h²·Z`，可按项定位是哪类特征出错。

### 本阶段修掉的缺陷

| # | 缺陷 | 影响 | 修复 |
|---|---|---|---|
| 1 | Curator 产出的 bullet 顺序按**分节分组**，与 operation 顺序不一致 | 用 `zip` 配对会把 meta 挂到错误的 bullet 上（实测把验证规则的 meta 挂到了失败模式上） | 改为按 content 精确匹配 → token 集合匹配 → 无匹配则标 `untracked` 并记入 `skipped` |
| 2 | 短文本 Jaccard 对一词之差过于敏感（6 token 时 0.71 < 0.85） | 真实重复可能漏判 | 保留阈值，但文档与测试按较长规则验证；短条目退化为「归一化后完全相等」 |

### 变更文件

- 新增：`eval/cad/{playbook.py,curator.py,prompts/cad_curator.py}`、`configs/playbooks/cad_seed_initial.txt`、`tests/cad/{test_playbook,test_cad_curator}.py`
- 修改：`ace/core/curator.py`、`eval/cad/run.py`
- 文档：`docs/PHASE6_PLAN.md`

---

## Phase 6 — 端到端闭环 + 对照基线骨架 ✅ 完成（2026-12-11）

### 交付物

| 文件 | 作用 |
|---|---|
| `scripts/demo_closed_loop.py` | 闭环 demo：adapt（train/val-only 配置）→ v0（空模板）→ v1（适应后），产出 `demo_report.json` + `playbook_diff.md` + 三份 `metrics_*.json` |
| `eval/cad/metrics.py` | 从产物目录离线重算 12 项指标 + `aggregate_metrics`（均值/std/求和） |
| `eval/cad/baselines.py` | `NoOpReflector` / `NoOpCurator`（B0–B2 用，永不调用 API） |
| `eval/cad/run.py` | 三个基线开关：`--playbook-mode {none,static,retrieved,evolved}`、`--feedback-mode {text,evidence}`、`--no-reflection` |
| `configs/playbooks/cad_static_rules.txt` | B1 固定规则（9 节，9 条参数化规则） |
| `configs/playbooks/cad_retrieved_notes.txt` | B2 只读快照（来源与派生运行记录在文件头，可审计） |
| `scripts/build_seed_tasks.py` | 数据集扩到 **30 条（15/7/8）**，新增 `metadata.family` |
| `tests/cad/{test_metrics,test_demo_closed_loop}.py` + `test_run_wiring` 扩展 | 新增 19 个测试 |

### 测试与实跑

| 项目 | 结果 |
|---|---|
| `pytest tests/cad` | **197 passed in 54.43s** |
| 数据集重建 | 30/30 参考程序一次通过，GT 全部内核测量（含六棱柱 10392.305、梯形棱柱 8000、沉头孔 23462.788 等） |
| 闭环 demo（`--limit-train 2 --limit-test 2`） | adapt：3 次执行、6 条经验、`non_param=0.0`、证据覆盖 1.0；v0/v1 各 2 次执行；生成 diff 与报告 |
| B0 基线（`--playbook-mode none --no-reflection`） | 初始 playbook 为空、`entries_total=0`、`skipped_curation_calls` 记录正常 |
| 官方 finance/mind2web | 未受影响 |

### 关键结论与限制

1. **demo 的 Δ=0**：两条测试任务（贯穿槽、圆角+孔）在 v0 空 playbook 下就已 1.0，说明**当前测试集对模型太容易**，无法测出迁移收益。这不否定机制，但意味着 Phase 7 必须先做「B0 摸底」，把饱和任务标出来或补充更难的任务。
2. 指标已可离线重算：即使没有 API，也能从 `cad_execution_summary.json`、`detailed_llm_logs/`、`geometry_report.json` 复算 12 项指标。
3. B0 的空 playbook 需要显式覆盖：`ACE.__init__` 对空字符串会回退到官方 7 分节模板，`run.py` 在 `playbook-mode none` 时把 `playbook`/`best_playbook` 置空（有测试保障）。

### 本阶段修掉/规避的缺陷

| # | 问题 | 处理 |
|---|---|---|
| 1 | demo 的 adapt 阶段若用完整数据配置，会额外跑 initial/final 测试（多花钱） | 写入 train/val-only 的临时配置 |
| 2 | v1 阶段换目录后 sidecar 为空，导致质量指标显示 0 | demo 用 adapt 的 sidecar 重算 v1 质量并覆盖指标 |
| 3 | `non_parametric_rate` 把「未被 sidecar 跟踪的条目」也算作非参数化 | 改为只在 tracked 条目上计算，并新增 `tracked_entries` |
| 4 | before/after 共用目录会让 CAD 执行缓存掩盖差异 | 三个阶段各自独立 `run_root` |

---

## Phase 6.5 — B0 摸底与数据集诊断 ✅ 完成（2026-12-11）

在开始 Phase 7 之前先用 B0（空 playbook + 无反思）测了一遍全部 30 条任务，结果决定后续路线：

| 检查 | 结果 |
|---|---|
| B0 总体准确率 | **29/30 = 96.7%**（唯一失败是 `cad-seed-026` 的 `syntax_error`，不是几何能力问题） |
| 按族 | basic 6/6、hole 7/8、fillet 5/5、cut 5/5、combo 5/5、boss 1/1 |
| 判分强度探针 | 把 `cad-seed-005` 的 4 个孔从 (±20,±12) 移到 (±10,±5)：**同体积、同包围盒 → 判 PASS** |

两个结论：

1. **难度饱和**：所有对照组都会落在 ~97%，跑 5 组 × 3 次也不会有区分度。当前数据集只能支撑流程验证与 demo，**不能支撑 RQ1–RQ4**。
2. **判分过弱（更严重）**：只靠 `solid_count + bbox + volume`，孔位错误、槽方向错误等都能通过。这既会高估 B0，也会让 Reflector 学到「位置不重要」这类错误经验。

因此 Phase 7 的前置不是「加更多题」，而是：**先补 Level 3 判分（孔数/孔径/孔位/通盲/壁厚/同轴等），再用难度筛选重建数据集**。

---

## Phase 7A — Level 3 判分 + 外部数据集导入 ✅ 完成（2026-12-11）

### 7A.1 Level 3 判分（`cadkit/features.py` + 扩展的 `geometry_inspector`）

| 能力 | 实现 |
|---|---|
| 圆柱面凹凸分类 | `BRepAdaptor_Surface` 法向 · 径向方向 + 面朝向 → `convexity: concave/convex`（半径相同也能区分孔与圆角） |
| 轴向范围 | 面顶点投影到轴向（全局投影，便于同轴合并） |
| 通/盲孔判定 | `BRepClass3d_SolidClassifier` 在孔两端外 0.2 mm 取点分类；**不再**与全局 bbox 比较（台阶件会误判） |
| 孔规格派生 | 按半径分组 → 数量/直径/位置（轴线与 bbox 中心最近点）/通盲；多直径输出 `groups` |
| 平面清单 | 有向平面（法向/偏置/面积）→ 壁厚 = 对向平行面最小距离 |
| 新约束 | `holes`、`through_all`、`wall_thickness`（带容差与逐项 check） |

**关键回归**：4 个孔从 (±20,±12) 移到 (±10,±5)，体积/包围盒完全相同，以前 PASS，现在 `holes.positions` FAIL。

### 7A.2 数据集

- `build_seed_tasks.py` 现在**从参考几何派生** `holes`/`through_all`/`wall_thickness`（不是手写）。
- 扩到 **36 条（18/9/9）**，新增 4 个更难族：`shell`（抽壳/薄壁）、`loft`（圆台）、`multi_body`（双实体）、`interaction`（孔切槽端、先孔后圆角）。

### 7A.3 外部数据集（Text-to-CadQuery）

| 项目 | 结果 |
|---|---|
| 来源 | `ricemonster/Text-to-CadQuery`（HF，175,764 条 description + CadQuery code，确定性 cad_vec→CadQuery），CC BY-NC-SA 4.0 |
| 下载 | Python `urllib` + `Range` 取 4 MB 切片（3,402 条）；PowerShell `Invoke-WebRequest` 直连 TLS 失败 |
| 导入器 | `scripts/import_external_tasks.py`：清洗代码 → 子进程执行 → 从参考几何派生约束 → JSONL（记录 source/license/sha，不存代码） |
| 结果 | **120 条全部导入**（109 单实体 / 9 双实体 / 2 三实体；45 条含孔） |
| 单位坑 | 外部模型归一化到 ~1 单位、描述用「米」→ `--units m` + 0.001 级公差 |
| 落盘 | 原始下载与派生 JSONL 均不进仓库（NC 许可 + 可重生成），只提交导入器与配置 |

### 7A.4 难度对比（最重要）

| 数据集 | B0（空 playbook、无反思）通过率 |
|---|---|
| 自建 36 条 | **35/36 ≈ 97.2%**（唯一失败是随机 `syntax_error`） |
| 外部 30 条抽样 | **14/30 ≈ 46.7%** |

结论：**外部数据才有实验需要的区分度**；自建集作为「同族迁移」训练侧与回归集。

### 变更文件

- 新增：`cadkit/features.py`、`scripts/import_external_tasks.py`、`eval/cad/data/external_config.json`、`tests/cad/{test_features,test_import_external}.py`
- 修改：`cadkit/{geometry_inspector,validator}.py`、`scripts/build_seed_tasks.py`、`.gitignore`
- `pytest tests/cad` → **215 passed in 57.01s**

---

## Phase 7B-0 — Topology 判分 ✅ 完成（2026-12-11）

### 实现

| 层 | 改动 |
|---|---|
| `cadkit/features.py` | 新增 `derive_topology_spec()`：从参考几何派生 `faces` 与 `cylinders` 计数；**不派生 `edges`**（倒角等无害建模差异会让边数变化，容易误杀等价解） |
| `cadkit/validator.py` | 新增 `_check_topology()`：支持 `faces/edges/vertices/cylinders` 任意子集，默认容差 0，可用 `topology.tolerance` 放宽 |
| `derive_constraints_from_report` | 默认 `include_topology=True`，可关闭 |
| `build_seed_tasks.py` / `import_external_tasks.py` | 派生约束自动带上 topology |
| `tests/cad/test_features.py` | 新增 6 个用例：计数、等价构造共享拓扑、同体积不同形状被抓、容差放宽、可关闭 |

### 为什么这样设计

用探针验证了三种等价构造的拓扑一致性：

| 构造 A | 构造 B | faces/edges/cylinders | 结论 |
|---|---|---|---|
| `hole(6)` | `circle(3).cutThruAll()` | 7/15/1 = 7/15/1 | 等价解通过 ✓ |
| `circle(20).extrude(20)` | `cylinder(20,20)` | 3/3/1 = 3/3/1 | 等价解通过 ✓ |
| 长方体 | 顶边 0.01 倒角（体积差 4e-5） | 6 vs 10 faces | 被判 FAIL（`topology.faces`）✓ |

第二种对比正是拓扑判分的价值：体积、包围盒都在容差内，只有面数能识破。

### 验证

| 项目 | 结果 |
|---|---|
| `pytest tests/cad` | **221 passed in 62.58s** |
| 合成 36 条 B0 | 97.2%（与加拓扑前一致，无假阴性） |
| 外部 30 条 B0 | **50.0%**（加拓扑前 46.7%；无假阴性，仍处于可用区间） |

### 变更文件

- 修改：`cadkit/{features,validator}.py`、`scripts/{build_seed_tasks,import_external_tasks}.py`、`eval/cad/data/cad_seed_*.jsonl`、`tests/cad/test_features.py`

---

## Phase 7B-1 — 任务筛选器 ✅ 完成（筛选执行待重跑）（2026-12-11）

### 交付物 `scripts/filter_tasks.py`

| 门 | 实现 | 实测（外部 120 条） |
|---|---|---|
| **G2 文本-约束一致性** | 解析数字（普通数字 + Text2CAD 的英文拼写数字，如 "zero point one one four nine" → 0.1149）；要求指令中出现 bbox 三边与孔径（相对容差 20%），覆盖率 ≥0.5 | **113/120 保留（94%）** |
| **G3 去重** | 相同 `reference_program_sha256` 或指令 token Jaccard ≥0.9 | 0 条重复 |
| **G4 可解性筛选** | 每任务跑 N 次 B0（空 playbook / 无反思），保留通过率 ∈ (0,1) | 已实现 |
| **G4b 预算可行性** | 统计每次调用的 completion tokens；命中 `max_tokens` 上限的任务判为 `infeasible_budget`（空响应是预算问题，不是能力问题） | 已实现 |

测试：15 个用例（数字解析、覆盖率、去重、阈值、预算门），`pytest tests/cad` → **236 passed**。

### 重要发现：8k 预算把外部数据"变难了"

第一次筛选（`max_tokens=8192`，113 条 × 1 次）结果被预算污染：

| 指标 | 值 |
|---|---|
| 通过 | 46/113（40.7%） |
| `syntax_error` | 59（52%）——**全部是空响应**（`extract_answer` 回退成 "No final answer found"） |
| 每任务 completion tokens | 中位数 **8192**（即一半调用撞上限） |
| 按实体数 | 单实体 102 条：49 条撞上限、46 条通过；多实体 11 条：6 条撞上限、**0 条通过** |

用 32k 预算的探针（前 15 条）：**7/15 = 46.7%**，仍有 5 条撞 32768 上限。

结论：
1. **之前测得的 B0 ≈ 47–50% 是下界**，其中相当部分是预算截断造成的假失败；
2. 外部数据的真实难度必须用 **32k 预算 + 预算可行性筛选**重测；
3. 多实体/装配类描述（含 offset/rotation）对当前单实体流水线不合适，建议只保留 **单实体** 子集。

### 变更文件

- 新增：`scripts/filter_tasks.py`、`tests/cad/test_filter_tasks.py`、`configs/llm/deepseek_flash_high_32k.json`
- 修改：`.gitignore`（`data/curated/`）、`docs/DATA_PIPELINE.md`（G4b）

---

## Phase 7B-2 — 生成器 + 实验矩阵 + 消融开关 ✅ 代码完成（筛选运行中）（2026-12-11）

### 交付物

| 文件 | 内容 |
|---|---|
| `scripts/generate_tasks.py` | 9 个族（box/cylinder/holes/pocket/slot/boss/fillet/chamfer/cylinder_hole）× 参数采样 × 3 种指令风格（terse/standard/verbose）；参考程序由模板生成、GT 由内核测量、约束派生；确定性 seed |
| `scripts/run_experiment.py` | B0–B4 + A2/A3/A4 矩阵；每组只由 CLI 开关区分；`--resume`、`--dry-run`、`--limit`；聚合 mean±std 并生成 `RESULTS.md` |
| `eval/cad/data_processor.py` | `grading_mode`：`constraints`（默认）/ `execution`（消融 A4：只看执行成功） |
| `eval/cad/playbook.py` | `ablate_applicability`（A2：applicability 置空）、`ablate_curation_passes`（A3：关掉去重/晋升/淘汰/剪枝） |
| `eval/cad/run.py` | `--grading-mode`、`--ablate-applicability`、`--ablate-curation-passes`，全部写入 `run_config.json` |
| `tests/cad/{test_generate_tasks,test_run_experiment}.py` + 追加用例 | 新增 21 个测试 |

### 生成器质量（200 条）

| 指标 | 结果 |
|---|---|
| 任务数 | 200（train 140 / val 30 / test 30） |
| 族分布 | 9 族，每族 21–23 条 |
| 文本-约束覆盖率（G2） | 均值 **0.998**，200 条中 199 条为 1.0（1 条 boss 的 standard 风格未写总高） |
| 约束 | 全部由参考几何派生：solid/bbox/volume/holes/through/topology |
| 退化参数防护 | fillet 半径恒 < min(L,W)/2，孔位留边距，chamfer < T/2（有测试） |

### 实验矩阵设计

| 组 | playbook | feedback | reflection | 额外 |
|---|---|---|---|---|
| B0 | none | evidence | off | – |
| B1 | static | evidence | off | – |
| B2 | retrieved | evidence | off | – |
| B3 | evolved | text | on | – |
| B4 | evolved | evidence | on | – |
| A2 | evolved | evidence | on | 不存 applicability |
| A3 | evolved | evidence | on | 关闭去重/晋升/淘汰 |
| A4 | evolved | evidence | on | 只用执行状态判分 |

### 预算决策（本轮实测）

32k 预算下，单次"撞上限"调用要 **~150 s**（如 1174 prompt → 32768 completion）。按 1/3 撞上限估算，外部 109 条 × 2 次需要 **~3.5 小时**，不划算。因此改为：

- **生成集**：指令短、程序短，用 8k 预算筛选 200 条 × 2 次（后台运行中）；
- **外部集**：先筛出 87 条"单实体 + 指令 ≤700 字符"的廉价子集，留作**外部有效性探针**（小规模、单独报告），不参与主实验。

### 测试

`pytest tests/cad` → **253 passed in 81.19s**。

---

## Phase 7B-3 — 预实验 ⏳ 下一步

1. 等生成集筛选完成：保留 B0 通过率 ∈ (0,1) 的任务作为主测试集（预计 20–50 条）；
2. 用 87 条外部廉价子集跑一次 B0（8k），得到"外部有效性"基线；
3. 预实验：B0 vs B4 × 20–30 条 × 2 次（约 150–200 次调用），看效应量；
4. 若效应 ≥10 个百分点，再跑全量 B0–B4 + A2–A4。

### 预算与难度校准实测（本轮）

| 实验 | 结果 | 解读 |
|---|---|---|
| 生成集 40 条（9 族）B0 @8k | **40/40 = 100%** | 参数化简单任务全部饱和 |
| 硬组合族 30 条 B0 @8k | 0 通过，**17/30 撞 8k 上限** | 硬任务在 8k 下连程序都写不完 |
| 硬组合族前 5 条 B0 @32k | **1/5 = 20%**（1 条撞 32k） | 硬任务在充足预算下大多仍然失败 |

结论：模型能力呈**双峰**——简单族 ≈100%，硬组合族 ≈0–20%，中间地带很窄。要做有区分度的实验，必须造出"中等难度"任务（2–3 个相互作用特征 + 严格 Level 3 约束），并用 2–3 次重复估计通过率（0/1 单次无法区分"难"与"不可能"）。

因此新增了两个硬组合族（`hard_plate`、`hard_housing`：多孔 + 凹槽 + 圆角，含孔位与壁厚约束），并给生成器加了 `--families` 以单独生成。

---

## Phase 7B-3 — 中等难度任务与筛选 ✅ 部分完成（2026-12-11）

### 新增中等难度族（`scripts/generate_tasks.py`）

4 个"2–3 个相互作用特征"的族，目标 B0 通过率 20–60%：

| 族 | 结构 | Level 3 约束 |
|---|---|---|
| `med_holes_pocket` | 板 + 2 孔 + 居中凹槽 | 孔位/孔径、凹槽（体积/拓扑） |
| `med_fillet_holes` | 板 + 竖边圆角 + 2 孔（对角布置） | 孔位、圆角（凸圆柱计数） |
| `med_boss_holes` | 板 + 凸台 + 2 孔 | 孔位、凸台（凸圆柱） |
| `med_slot_holes` | 板 + 贯穿槽 + 2 孔 | 槽端两圆柱 + 孔（多直径 groups） |

### 首次筛选（40 条 × 3 次，8k）

| 通过率 | 任务数 | 处理 |
|---|---|---|
| 0.0 | 1 | 不可解，丢弃 |
| 0.333 | 7 | **保留** |
| 0.667 | 9 | **保留** |
| 1.0 | 22 | 饱和，丢弃 |
| （另）撞 8k 上限 | 4 | `infeasible_budget`，丢弃 |

结果：**13 条中等难度任务**（保留率 33%），验证了"3 次重复 + 1/3–2/3 区间"这套筛选能造出有区分度的测试集。8k 下仍有 4/39 截断，因此下一轮把预算提到 16k。

120 条候选 × 3 次（16k）的筛选启动后发现**吞吐异常**：前 10 次调用本身 7–24 s（无截断），但整体只有约 **1 条任务/分钟**（比按调用延迟估算慢 ~7 倍），与 API 限流/重试一致；360 次调用需要数小时，已中止。

**当前可用测试集**：上面 40 条筛出的 **13 条中等难度任务**（8 条 rate=0.667、5 条 rate=0.333，覆盖 4 个中等族），已存为 `data/curated/medium_test.jsonl` + `curated_config.json`（gitignored，可由生成+筛选脚本重建）。

### 实验入口冒烟（B0，2 条任务）

`run_experiment.py` 端到端跑通：约束满足率 0.500、执行成功率 1.000、有效形状 1.000，产物在 `results/experiments_smoke/B0/r1/`（该临时目录已清理）。说明矩阵执行的"adapt→eval→metrics→RESULTS.md"链路可用。

### 修复

- 生成器模板里 `p[int('px')]` 的笔误导致 3 个中等族全部抛异常（只生成了 pocket 族）；已修正并加测试（8 个用例，含族覆盖、指令一致性、未知族报错）。

---

## Phase 7B-4 — 预实验与一个关键判分 bug ✅（负结果）（2026-12-12）

### 首次预实验（13 条中等任务，B0 vs B4）

| 预算 | B0 | B4 |
|---|---|---|
| 16k | 13/13 = 1.000 | 11/13 = 0.846 |
| 8k | 12/13 = 0.923 | 11/13 = 0.846 |

B4 未优于 B0，且两次 B4 失败经核查都是**真实的模型错误**（`cutThroughAll` 拼写错误；boss 基座平移错位）。

### 但更重要的是：发现并修复了一个判分 bug

首次 16k 运行时 B4 被判 11/13，其中 4 条"失败"的几何**完全正确**（体积误差 1e-6），只是 **OCCT 把每个孔拆成了两个半圆柱面**（因为模型把槽和孔画在同一个 cutter 里一次 extruded）。旧判分按**面**计数，于是把 1 个孔算成 2 个 → 误判。

修复（`cadkit/features.py` + `validator.py`）：

| 问题 | 修复 |
|---|---|
| 孔按圆柱**面**计数 | 改为按**轴线 + 半径**合并（`hole_entries`），一个孔无论被拆成几瓣都算 1 个 |
| 拓扑用**面数** | 改为只派生**圆柱轴线数**（`hole_axis_count`），面/边数不再参与判分 |
| 失去形状守卫 | 新增**表面积**约束（`area`，相对容差 1e-5）：表面积与构造方式无关，0.01 mm 倒角仍能被抓住 |

验证：等价构造（分开切 vs 一次 cutter）现在通过；0.01 mm 倒角仍被 `area` 判错；`pytest tests/cad` → **256 passed**。

### 被这个 bug 污染的结论

- 之前的"13 条中等任务 rate=1/3–2/3"很大程度是**误判**造成的：修复后同一批任务 B0 = 92–100%（饱和）。
- 因此 **Phase 7B-3 的难度校准需要重做**，改用真正困难的族（`hard_plate`/`hard_housing`，B0 ≈ 20%）在 16k 预算下筛 3 次。

---

## Phase 7B-5 — 硬族难度校准（进行中）（2026-12-12）

### 设计

- 生成 **60 条硬组合任务**（`hard_plate` 27 / `hard_housing` 33，4–5 个相互作用特征：多孔 + 凹槽 + 圆角）；
- 在 **16k 预算**下跑 B0 **3 次**，保留通过率 ∈ [1/3, 2/3] 的任务；
- 校准预算必须与实验预算一致（这是上一轮被 bug 掩盖的教训）。

### 第一次重复（60 条，16k）

| 指标 | 值 |
|---|---|
| B0 通过 | **26/60 = 43.3%**（正好落在目标区间 30–50%） |
| 执行状态 | success 30、runtime_error 18、syntax_error 12 |
| 失败类型 | runtime_error 18、syntax_error 12、constraint_violation 3、dimension_mismatch 1 |
| completion tokens | 中位数 10,657，**12/60 撞 16k 上限**（20%） |

说明：
- 硬族终于给出了实验需要的 headroom（简单/中等族饱和，硬族 43%）；
- 12 条撞上限的会被 G4b 判 `infeasible_budget` 剔除，不进入测试集；
- `runtime_error` 18 条多为 API/几何推理错误（如把槽当孔、刀具未穿透），正是反思机制要利用的信号。

### 三次重复完成后的筛选结果（60 条，16k）

| 通过率 | 任务数 | 处理 |
|---|---|---|
| 0/3 | 20 | `unsolvable` |
| **1/3** | **13** | **保留** |
| **2/3** | **16** | **保留** |
| 3/3 | 11 | `saturated` |
| 撞 16k 上限 | 23 | `infeasible_budget`（38% 的硬任务至少一次撞上限） |

最终保留 **15 条**（7 条 1/3 + 8 条 2/3；hard_housing 8 / hard_plate 7），已存为 `data/curated/hard_test.jsonl`，配置 `hard_config.json`。

复现命令：

```powershell
& $py scripts\generate_tasks.py --out .scratch --name hard2 --count 60 --seed 73 `
    --families hard_plate,hard_housing --styles standard
& $py scripts\filter_tasks.py --input .scratch\hard60.jsonl --out .scratch\screen_hard60 `
    --name hard60 --attempts 3 --max-tokens 16384 --keep-min 0.32 --keep-max 0.68
```

预实验（B0 vs B4，适应集另用 10 条硬任务）已在后台启动。

---

## Phase 7B-6 — 硬任务预实验：首个正面结果 ✅（2026-12-12）

### 设置

- 测试集：15 条硬组合任务（`hard_test.jsonl`，B0 校准通过率 1/3–2/3，hard_housing 8 / hard_plate 7）
- 适应集：**另取 10 条硬任务**（hard2 seed 73 的 train 前 10 条，同族不同参数），16k 预算，1 epoch
- 对照组：B0（空 playbook、无反思）vs B4（几何证据 + CAD Playbook + Delta 更新），各 1 次

### 结果

| 组 | 约束满足率 | 执行成功率 | 有效形状率 | 条目 | 非参数化率 | 证据覆盖 |
|---|---|---|---|---|---|---|
| B0 | **0.533（8/15）** | 0.600 | 0.600 | 0 | – | – |
| B4 | **1.000（15/15）** | 1.000 | 1.000 | 22 | 4.5%（1/22） | 100% |

逐任务配对：**7 条从 fail → pass，0 条从 pass → fail**；单侧符号检验 **p = 0.0078**。

### Playbook 内容（22 条，全部 `candidate`）

- `cfs-00007`（helpful=6）：housing 类零件的最优操作顺序「stock → 居中凹槽 → 一次圆角（同时圆外环与凹槽环）→ 钻孔」，并给出孔轴要避开圆角弧区的条件；
- `cdr-00001`（helpful=8）：当约束里的"孔组位置"恰好等于（凹槽半尺寸 − 圆角半径）偏移时，应理解为**圆角产生的凹角圆柱面**，而不是额外钻孔；
- `cfs-0019`：凹槽内的盲孔，其深度要从**凹槽底**量起，体积核算不能按整块厚度重复扣除；
- 其余为内核性质、失败模式、验证规则。

这些是**结构性策略**（操作顺序、约束语义解释、体积核算方式），不是具体尺寸——`non_parametric_rate = 4.5%` 佐证。

### 必须声明的局限

1. **1 次重复、15 条任务**，符号检验虽显著，但样本小；
2. **同族迁移**（适应与测试都是 hard_plate/hard_housing）→ 只能支持"同族迁移"，尚不能支持"跨族迁移"；
3. **B3（纯文本反思）尚未跑**，所以还不能把增益归因于"几何证据"而非"Playbook 累积"本身；
4. B0 的 0.533 与筛选时的校准一致（1/3–2/3），说明测量稳定。

### B3 对照（纯文本反思，同适应集/同测试集）

| 组 | 约束满足率 | 执行成功率 | Playbook 条目 |
|---|---|---|---|
| B0（无记忆） | 0.533（8/15） | 0.600 | 0 |
| **B3（纯文本反思）** | **0.733（11/15）** | 0.800 | 19 |
| **B4（几何证据 + CAD Playbook）** | **1.000（15/15）** | 1.000 | 22 |

逐任务配对（单侧符号检验）：

| 比较 | 修好 | 弄坏 | 不一致对 | p |
|---|---|---|---|---|
| B0 → B3 | 5 | **2** | 7 | 0.227 |
| B3 → B4 | **4** | **0** | 4 | 0.0625 |
| B0 → B4 | 7 | 0 | 7 | **0.0078** |

关键观察：**纯文本反思会弄坏 2 条 B0 本来能做的任务，而证据驱动的反思 0 条回归**——这正好支撑 RQ2（几何证据减少错误经验）。

完整结果表见 `docs/RESULTS.md`（由 `results/*/metrics.json` 生成，不手写数字）。

### 重复 2（已完成）

| 组 | r1 | r2 | 均值 ± std |
|---|---|---|---|
| B0 | 0.533 | 0.733 | 0.633 ± 0.141 |
| B3 | 0.733 | 0.933 | 0.833 ± 0.141 |
| **B4** | 1.000 | 0.933 | **0.967 ± 0.047** |

配对（任务 × 重复，30 观测）：B0→B4 +10/−0（p≈0.001）；B0→B3 +9/−3（p=0.073）；B3→B4 +5/−1（p=0.109）。

按族（2 次合并）：housing B0 11/16 → B3 16/16 → B4 16/16；plate B0 8/14 → B3 9/14 → **B4 13/14**。
→ **证据的增益集中在 hard_plate**（几何细节决定成败的族），housing 上纯文本反思已足够。

### 跨族迁移（已完成，双向）

| 迁移方向 | B0 基线 | B4（跨族适应） | B4（同族适应，参考） |
|---|---|---|---|
| plate → housing | 0.688 | **0.875**（7/8） | 1.000（16/16） |
| housing → plate | 0.571 | **0.857**（6/7） | 0.929（13/14） |

跨族迁移**两个方向都为正**，但明显弱于同族迁移——说明经验里既有可跨族复用的部分（操作顺序、体积核算），也有族内特有的部分（孔/圆角交互的具体条件）。

### 五组完整对照（每组 2 次重复，15 条硬任务）

| 组 | 约束满足率 | 执行成功率 | 相对 B0 |
|---|---|---|---|
| B0 无记忆 | 0.633 ± 0.141 | 0.667 | – |
| B1 静态规则 | 0.700 ± 0.047 | 0.733 | +0.067（p=0.395） |
| B2 检索笔记 | 0.667 ± 0.094 | 0.667 | +0.033（p=0.500） |
| B3 纯文本反思 | 0.833 ± 0.141 | 0.900 | +0.200（p=0.073） |
| **B4 几何证据 + CAD Playbook** | **0.967 ± 0.047** | **1.000** | **+0.333（p=0.00098）** |

按族（2 次合并）：

| 族 | B0 | B1 | B2 | B3 | B4 |
|---|---|---|---|---|---|
| hard_housing | 11/16 | 10/16 | 11/16 | **16/16** | **16/16** |
| hard_plate | 8/14 | 11/14 | 9/14 | 9/14 | **13/14** |

读法：
- **静态规则/检索笔记几乎无增益**（B1/B2 与 B0 差异不显著）——"有知识但不更新"不够；
- **B3 的增益集中在 housing**（11/16 → 16/16），plate 上无效（9/14）；
- **B4 在 plate 上补上了 B3 缺的那部分**（9/14 → 13/14），这是几何证据的直接作用。

完整表格与逐任务矩阵见 `docs/RESULTS.md`；跨族结果见 `docs/RESULTS_XFAM.md`。

### 测试集扩充（2026-12-13）

为把统计功效做稳，新增 40 条硬候选（seed 97）并同样在 16k 下筛 3 次：

| 通过率 | 任务数 | 处理 |
|---|---|---|
| 0/3 | 15 | unsolvable |
| 1/3 | 7 | 保留 |
| 2/3 | 12 | 保留 |
| 3/3 | 5 | saturated |
| 撞上限 | 14 | infeasible_budget |

新增保留 13 条（重命名 `g3-*` 以避免与旧集 id 冲突），与原 15 条合并为 **28 条**测试集（`hard_test30.jsonl`，hard_housing 16 / hard_plate 12；通过率分布 17×2/3、8×1/3）。

### 28 条测试集结果（2 次重复，16k）

| 组 | 约束满足率 | 执行成功率 |
|---|---|---|
| B0 | 0.607 ± 0.051 | 0.643 |
| B3 纯文本反思 | 0.679 ± 0.151 | 0.804 |
| **B4 几何证据 + CAD Playbook** | **0.946 ± 0.025** | 0.964 |

配对（任务 × 重复，56 观测）：

| 比较 | 修好 | 弄坏 | 单侧 p |
|---|---|---|---|
| B0 → B3 | 16 | **12** | 0.286 |
| B0 → B4 | 19 | **0** | < 0.00001 |
| **B3 → B4** | **17** | **2** | **0.00036** |

按族（2 次合并）：

| 族 | B0 | B3 | B4 |
|---|---|---|---|
| hard_housing（16 条） | 20/32 | 22/32 | **30/32** |
| hard_plate（12 条） | 14/24 | 16/24 | **23/24** |

关键变化（相对 15 条版本）：

1. **B3 相对 B0 的优势消失**（+16 修好，但**弄坏 12 条**，p=0.29）——扩样本后看清了：纯文本反思是**高方差、大量回归**的；
2. **B3 → B4 变得显著**（17 修好 / 2 弄坏，p=0.00036），这是之前 p=0.109 的弱环节，现在站住了；
3. **B4 零回归**（19 修好 / 0 弄坏）——证据驱动反思不引入错误经验；
4. plate 族（12 条）B4 拿到 23/24，而 B3 只有 16/24，说明几何证据的作用在"几何细节决定成败"的族上最明显。

注意：15 条版本里 B3 = 0.833，扩样本后降到 0.679——这不是矛盾，而是**新增的 13 条任务对纯文本反思更难**，说明小样本结果确实不可靠，扩容是必要的。

主结果表已更新为 `docs/RESULTS.md`（28 条版本），15 条版本保存在 `docs/RESULTS_15.md`。

### A2/A3 消融结果（28 条，2 次重复）

| 组 | 说明 | 约束满足率 | housing | plate |
|---|---|---|---|---|
| B0 | 无记忆 | 0.607 | 20/32 | 14/24 |
| B3 | 纯文本反思 | 0.679 | 22/32 | 16/24 |
| **B4** | 完整方法 | **0.946** | 30/32 | 23/24 |
| A2 | 去 applicability | 0.839 | 27/32 | 20/24 |
| A3 | 去去重/晋升/淘汰/剪枝 | 0.893 | 31/32 | 19/24 |

| 比较 | 修好 | 弄坏 | 单侧 p |
|---|---|---|---|
| B4 vs A2 | 8 | 2 | **0.055** |
| B4 vs A3 | 6 | 3 | 0.254 |
| A2 vs A3 | 5 | 8 | 0.867 |
| B4 vs B3 | 17 | 2 | **0.0004** |

解读：

1. **applicability 元数据有实质贡献**（−0.107，p≈0.055）：检索时"这条经验适用于什么任务"的结构化描述，决定了能否挑对条目；
2. **剪枝/晋升机制贡献较小**（−0.053，p=0.25）：10 条适应样本下重复与晋升压力本来就低；它主要在 plate 族上有用（19/24 vs 23/24）；
3. **两个消融仍远高于 B3**（0.679）——主要贡献来自"证据驱动 + 有一本可更新的手册"，而非整理启发式本身。

完整表见 `docs/RESULTS_ABLATION.md`。

### 五组完整梯度（28 条，2 次重复）✅

| 组 | 约束满足率 | 执行成功率 | housing | plate |
|---|---|---|---|---|
| B0 | 0.607 ± 0.051 | 0.643 | 20/32 | 14/24 |
| B1 静态规则 | 0.679 ± 0.051 | 0.768 | 23/32 | 15/24 |
| B2 检索笔记 | **0.482 ± 0.025** | 0.536 | 16/32 | 11/24 |
| B3 纯文本反思 | 0.679 ± 0.151 | 0.804 | 22/32 | 16/24 |
| **B4 完整方法** | **0.946 ± 0.025** | **0.964** | **30/32** | **23/24** |

新发现：**B2 低于 B0**（10 修好 / 17 弄坏，变差方向 p≈0.061），且显著低于 B1（p=0.035）。
把未经验证的检索笔记直接注入上下文，会让模型误用不适用的规则——这正是 A2 消融
（去 applicability 后掉 0.107）要解释的机制。

`docs/RESULTS.md` 已更新为 5 组版本。

### 实验章节初稿 ✅

`docs/EXPERIMENT_DRAFT.md`：研究问题、数据与校准协议、判分设计（含两个防误判决定）、
五组主表、消融、跨族、失败类型分析、成本表、有效性威胁、复现命令、待补项。

### 下一步

1. B4 第 3 次重复（稳健性，~90 次调用）；
2. A2/A3 各补 1 次重复（把 p=0.055 做稳，~270 次调用）；
3. Level 4 几何相似度（Chamfer/Hausdorff）作为补充判分；
4. 方法章节初稿。

---

## Phase 7B-7 — 消融与跨族 ⏳ 下一步

1. 等 120 条 × 3 次（16k）筛选完成，取 1/3–2/3 区间的任务作为主测试集（目标 30–40 条）；
2. 外部探针：87 条廉价外部子集跑 B0 @8k（~90 次调用），作为外部有效性基线；
3. 预实验：B0 vs B4 × 30 条 × 2 次（~150 次调用），看效应量；
4. 若 Δ ≥ 10 个百分点，再跑全量 B0–B4 + A2–A4。

---

## Phase 7B-8 — 3 次重复与指标修正（2026-12-15）

### 完成的事

1. **B4 与 A2/A3 各补 1 次重复**，**B0/B1/B2/B3 也补 1 次**（全组 3 次重复，共 84 观测/组）；
2. 发现并修正一处**指标定义不一致**：`metrics.py` 的 `graded_correct` 只统计
   `constraints_passed`，而实际判分 `answer_is_correct` 要求 `status == "success"`。
   实例：`g3-hard_plate-0015` 约束通过，但 STEP 重新导入后 BRep 无效
   （体积/面积/包围盒一致，但 `is_valid=False`），判分判失败、指标却判通过。
   现已统一为「执行成功 ∧ 约束全部通过」，并新增 `constraints_passed_only` 供对照；
3. 新增 `scripts/recompute_metrics.py`（定义变更后从 eval 产物重算全部 `metrics.json`）、
   `scripts/build_ablation.py`（消融表由产物生成）；
4. 写 `docs/METHOD_DRAFT.md`（方法章节初稿）。

### 3 次重复主结果（28 条，16k）

| 组 | 约束满足率 | 执行成功率 | housing | plate |
|---|---|---|---|---|
| B0 | 0.690 ± 0.149 | 0.714 | 33/48 | 25/36 |
| B1 | 0.667 ± 0.041 | 0.738 | 34/48 | 22/36 |
| B2 | 0.595 ± 0.197 | 0.655 | 29/48 | 21/36 |
| B3 | 0.750 ± 0.164 | 0.869 | 36/48 | 27/36 |
| **B4** | **0.905 ± 0.074** | **0.964** | **44/48** | **32/36** |

配对（任务 × 重复，84 观测）：

| 比较 | 修好 | 弄坏 | p |
|---|---|---|---|
| B0 → B4 | 23 | 5 | **0.00046** |
| B3 → B4 | 20 | 7 | **0.0096** |
| B0 → B3 | 20 | 15 | 0.250 |
| B2 → B3 | 22 | 9 | 0.015 |
| B0 → B1 | 20 | 22 | 0.678 |
| B0 → B2 | 12 | 20 | 0.945（更差） |

消融（3 次重复）：B4 0.905、A2 0.857（11/7，p=0.24）、A3 0.881（9/7，p=0.40）
→ **两个消融与 B4 的差异均不显著**，此前 2 次重复时的 p=0.055 不再成立。

### 相对 2 次重复的诚实修正

| 之前的说法 | 3 次重复后 |
|---|---|
| B4 零回归 | **B4 有 5 次弄坏**（23 修好 / 5 弄坏），仍显著优于 B0 |
| B3→B4 p=0.00036 | p=0.0096（仍显著，但不再那么强） |
| A2 有显著贡献（p=0.055） | **p=0.24，不显著**；点估计方向仍是 A2 < A3 < B4 |
| B0 0.607 ± 0.051 | B0 0.690 ± 0.149（3 次重复，方差大：0.571–0.857） |
| B4 0.946 ± 0.025 | B4 0.905 ± 0.074（第 3 次为 0.821） |

结论：**主效应（B4 优于 B0 与 B3）稳健；消融的贡献不显著，需扩样本或降低断言强度**。

---

## Phase 7B-9 — 发现并修复「适应集/测试集重叠」泄漏（2026-12-15）

### 问题

扩展测试集时，测试任务来自 hard2（60 条）与 hard3（40 条）的**全部**候选；而适应集此前取的是
`hard2_train[:10]`。两者重叠 5 条：

```
gen-hard_housing-0000, gen-hard_housing-0002, gen-hard_housing-0009,
gen-hard_plate-0004, gen-hard_plate-0006
```

跨族实验的适应集也有重叠（plate 方向 3 条、housing 方向 4 条）。

**影响**：B3/B4/A2/A3 都是「先适应再测试」，适应阶段见过 5 条测试任务 →
playbook 可能包含针对这些任务的经验，结果不可用于论文。B0/B1/B2 不涉及适应，不受影响。

### 影响有多大（现有产物上按干净子集重算）

| 组 | 5 条泄漏任务 | 其余 23 条干净任务 |
|---|---|---|
| B0 | 13/15 = 0.867 | 45/69 = 0.652 |
| B3 | 10/15 = 0.667 | 53/69 = 0.768 |
| B4 | 13/15 = 0.867 | 63/69 = **0.913** |

方向未变（B4 仍显著优于 B0/B3），但**所有自主适应组的结果必须用干净适应集重跑**才能引用。

### 修复

- 新建**干净适应集 20 条**（hard2_train 中剔除与测试重叠的 5 条，plate 10 / housing 10），
  与 28 条测试集零重叠；配置 `data/curated/hard_adapt20_config.json`（原在 .scratch，清理时迁入）；
- 重跑 **B3/B4/A2/A3 × 2 次重复 × 28 测试**（适应 20 条），输出 `results/experiment_clean20/`，
  共 8 runs ≈ 864 次调用（后台）；
- 跨族实验的适应集需要同样剔除重叠任务后重做（暂不重跑，待主实验完成后处理）。

**教训**：任何「先筛测试集、再挑适应集」的流程，都必须对 `adapt ∩ test` 做显式断言检查。

---

## Phase 8 — ACE4CAD Studio（Web 应用，与 7B-9 后台实验并行）（2026-12-15）

### 交付物

| 文件 | 内容 |
|---|---|
| `app/server.py` | aiohttp 服务：`/`、`/api/generate`、`/api/jobs/{id}`、`/api/playbook`、`/api/history`、`/api/runs/{id}`、`/api/runs/{id}/{file}`、`/static` |
| `app/pipeline.py` | 生成 → 沙箱执行 → Level 0–3 检查 → STL → 证据 brief → Reflector → Curator → 持久化 |
| `app/static/{index.html,styles.css,app.js,viewer.js}` | 深色主题前端：提示输入、进度、3D 查看器（three.js r160 + OrbitControls，本地 vendored）、代码高亮、几何检查表、Playbook 更新、历史 |
| `app/static/vendor/{three.module.js,OrbitControls.js}` | 本地依赖（不依赖 CDN） |
| `app/seed/` | 默认种子 Playbook 快照（2026-12-17 刷新为 clean20 B4 r1 final_playbook，35 条；此前是 v3 B4 r3 的 19 条） |
| `docs/APP.md` | 使用说明、架构、offline→online adaptation 说明、隔离约定、限制 |
| `tests/cad/test_app_pipeline.py` | 6 个测试（JSON 解析、id 计数、状态目录隔离、种子存在） |

启动：`python -m app.server --port 8000`（当前开发实例在 8010，后台 job）。

### 已做的端到端验证

- 生成「40×30×8 长方体」：状态 success、约束检查通过、bbox/体积正确、STL 生成成功；
- 生成「40×30×8 带 6 mm 通孔」并开启在线更新：Generator → 执行 → Reflector → Curator 全链路完成，
  本次无新条目（19 条不变），返回 reflection 文本；
- 修复：服务启动时把 stdout/stderr 重配 UTF-8（Curator 打印 emoji 在 GBK 控制台下会抛
  UnicodeEncodeError 并中断请求）。

### 与实验的关系（重要）

- 应用状态全部在 `app/state/`（Playbook、meta/audit、runs、历史）；实验产物在 `results/`。
  两者互不读写，**用户使用不会改变任何实验结果**；
- 应用首次启动从最新已适应快照初始化 Playbook（`results/experiment_clean20` 的 B4 适应结果，或 `app/seed/playbook.txt` 快照；早期 v3 快照已清理）；
- 每次请求是一次 ACE step（生成→反思→整理），对应 ACE 的 online adaptation；
- 应用与后台实验共享 API 额度：大量交互使用会拖慢实验。

---

## Phase 7B-10 — 干净适应集（20 条）重跑结果（2026-12-16）

后台 `results/experiment_clean20/` 的 8 个 run（B3/B4 × 2 次重复，A2/A3 × 2 次重复，
适应集 20 条与测试 28 条零重叠）已完成。B0/B1/B2 不涉及适应，沿用其 3 次重复的参考运行（已复制到 `results/clean_main/`）。

### 主结果（28 条测试；干净适应组 2 次重复 / 参考组 3 次重复）

| 组 | 约束满足率 | 执行成功率 | housing | plate |
|---|---|---|---|---|
| B0 | 0.690 ± 0.149 | 0.714 | 33/48 | 25/36 |
| B1 | 0.667 ± 0.041 | 0.738 | 34/48 | 22/36 |
| B2 | 0.595 ± 0.197 | 0.655 | 29/48 | 21/36 |
| B3 | 0.768 ± 0.126 | 0.839 | 26/32 | 17/24 |
| **B4** | **0.911 ± 0.076** | **0.946** | **28/32** | **23/24** |

配对（同重复任务 × 重复，单侧符号检验）：

| 比较 | 修好 | 弄坏 | p |
|---|---|---|---|
| B0 → B4 | 18 | 1 | 0.00004 |
| B3 → B4 | 12 | 4 | 0.038 |
| B0 → B3 | 19 | 10 | 0.068 |
| B0 → B1 | 20 | 22 | 0.678 |
| B0 → B2 | 12 | 20 | 0.945（B2 更差） |
| B2 → B3 | 22 | 6 | 0.0019 |

### 消融（干净适应集 20 条，2 次重复）

| 组 | 约束满足率 | 相对 B4 | 修好/弄坏 | p |
|---|---|---|---|---|
| B4 | 0.911 | – | – | – |
| A2（去 applicability） | 0.857 | −0.054 | 8/5 | 0.29 |
| A3（去整理机制） | 0.929 | +0.018 | 4/5 | 0.75 |

**诚实结论**：扩大适应集（10→20 条）后，**两项消融仍不显著**；A3 甚至略高于 B4，
说明在当前规模下不能主张 applicability 元数据或去重/晋升/淘汰/剪枝有可测收益。
当前证据只支持"证据驱动反思 + 可更新手册"的整体效果。

### 产物

- `results/clean_main/`（B0/B1/B2 3 次 + B3/B4 2 次）与 `results/clean_ablations/`（A2/A3）
  是论文主结果的干净目录；
- `docs/RESULTS.md`、`docs/RESULTS_ABLATION.md` 已用干净结果重建（并修复 `build_results.py` 的
  按族分母问题——不同组重复次数不同时不能用全局重复数）；
- `docs/EXPERIMENT_DRAFT.md` 第 4/5/7/8/8.5 节已更新为干净结果；
- 干净跨族实验（`xfam2_*`，适应集来自 20 条干净集，分别 10 条 plate / 10 条 housing）
  已在后台启动：`results/xfam2_plate2housing`、`results/xfam2_housing2plate`。

### Web 应用

Web UI 实例已按要求关闭；手动启动命令：

```powershell
cd D:\ace4cad
& C:\ProgramData\anaconda3\envs\cad_agent\python.exe -m app.server --port 8000
```

（可选 `--reseed` 用最新适应快照覆盖应用 Playbook；详见 `docs/APP.md`。）

---

## Phase 7B-11 — 干净跨族迁移（2026-12-16）

| 方向 | 测试族 | B0 | B4 跨族 | B4 同族 | vs B0 |
|---|---|---|---|---|---|
| plate → housing | housing 16 | 0.688 | **1.000**（16/16） | 0.875（28/32） | +7/−0，p=0.008 |
| housing → plate | plate 12 | 0.694 | **0.667**（8/12） | 0.958（23/24） | +3/−4，p=0.77 |

**不对称迁移**：plate → housing 很强（甚至高于同族 0.875）；housing → plate 无收益。
解读：plate 的 Playbook 里有凹槽/圆角凹角圆柱、通孔顺序、体积核算等对 housing 也有用的机制；
housing 的"stock→pocket→fillet→bores"顺序对 plate 帮助有限（plate 的失败集中在孔位与体积核算）。
限制：每个方向 1 次、n=16/12，方向性证据。

结果表：`docs/RESULTS_XFAM.md`（已替换旧的重叠版本）；`docs/EXPERIMENT_DRAFT.md` 第 6 节同步更新。

---

## Phase 9 — 打包与新用户 README（2026-12-16）

- 新增 `requirements.txt`（运行时：cadquery==2.8.0、openai、python-dotenv、tiktoken、aiohttp）
  与 `requirements-dev.txt`（pytest + 可选扩展 faiss/sentence-transformers/scikit-learn/together/sambanova/datasets）；
- 新增根目录 `README.md`：项目介绍、与上游 ACE 的区别、实验结果摘要、目录结构、conda / venv 安装、
  `.env` 配置、**Web UI** 与 **命令行/实验** 两种使用方式、测试、数据说明、文档导航、常见问题；
- 上游 ACE 原始 README 移到 `docs/README_ACE.md`（修正相对链接，加归档说明）；
- `.python-version` 改为 3.11（与实测环境 3.11.18 一致）；
- 已验证：pip install --dry-run 解析通过、README 的 quickstart 命令（1 条任务）可用、
  `run_experiment.py` 示例命令 dry-run 通过、`pytest tests/cad` → 263 passed。

---

## Phase 9b — 产物/记录可追溯性（2026-12-16）

- Web 应用：为每次请求保存**原始 LLM 调用日志**（`app/state/llm_logs/<run_id>/*.json`，含 prompt/response/token），
  失败请求写入 `app/state/errors.jsonl`；完整输入/输出记录见 `app/state/runs_index.jsonl` 与 `app/state/runs/`；
- 新增 `scripts/show_task_result.py`：列出某次实验/评测的逐任务通过情况，或查看单个案例的
  「输入指令 → 模型程序 → GT 约束 → 逐项 expected vs actual」对比；
- 文档：`docs/APP.md` 增加「产物与运行记录」「查看实验案例与 ground truth 对比」两节；README 指向同处。

---

## Phase 9c — 前端历史记录弹窗（2026-12-16）

- 顶部新增「历史记录」按钮，弹出模态列表：每条显示时间、通过/未通过、自然语言输入摘要（截断 + 省略号，悬停显示全文）；
- 点击条目关闭弹窗并在主区域回填：输入框、CadQuery 代码、3D 模型（从 `model.stl` 重新加载，可旋转/缩放/平移）、
  几何检查表、Playbook 更新；支持刷新与 Esc/点背景关闭；左侧历史卡片保留并同步；
- 修复：切换到没有 STL 的旧记录时清除上一个模型，避免旧模型残留；
- 已用临时服务验证 `/api/history`、`/api/runs/{id}`、`/api/runs/{id}/model.stl` 全链路（一次生成 → 历史可查），
  `node --check` JS 语法通过；临时服务已关闭。

---

## Phase 9d — 前端两次失败案例的诊断与修复（2026-12-16）

用户在前端用一段"带 D 形把手的马克杯"长描述连续生成两次，均未通过检查。诊断：

- 两次运行 `status = no_result`、`program` 为空、无几何；查看 `app/state/llm_logs/<run>/generator_*.json` 发现
  `response_num_tokens = 8192`（8k 档位上限）、`response_length = 0`、耗时 ~66 s —— **Generator 的思考把 8k token 全部用完，返回空内容**，
  不是判分误判；
- 用 32k 档位重跑同一提示（临时探针目录，已清理）：产出程序，几何检查全部通过，但触发
  `step_roundtrip_mismatch`——`volume_rel_error = 1.18e-6`，略高于 runner 的 1e-6 阈值（STEP 解析本身有效、bbox 误差 1e-7）。

修复：

1. `cadkit/runner.py` / `step_io.py`：往返体积相对容差 1e-6 → 1e-4（0.01%），保留 BRep 有效性与 bbox 检查；
   历史 5 个 mismatch 案例都是"重新导入后 BRep 无效"，不受此改动影响，旧结果不变；
2. Web 应用：
   - 界面默认档位改为「长任务（32k，推荐）」；
   - `generator_empty` 检测 + `hint` 字段（空响应、STEP 往返、执行错误、约束不满足分别提示）；
   - 顶部界面显示提示条；状态徽标中文化；几何检查页展示 STEP 往返差异数值；
3. `pytest tests/cad` → 263 passed；`node --check` JS 语法检查通过。

---

## Phase 9e — 前端历史记录删除（2026-12-16）

- 历史记录（弹窗 + 左侧列表）每条右上角新增 `×` 删除按钮，确认后调用 `DELETE /api/runs/{run_id}`；
- 后端 `pipeline.delete_run()`：从 `runs_index.jsonl` 移除记录，删除 `runs/app-<run_id>/` 与 `llm_logs/<run_id>/`；
  **不触碰** `playbook.txt`/`playbook_meta.jsonl`/`playbook_audit.jsonl`（保留经验），也不触碰 `errors.jsonl`；
  删除前做路径归属校验（只删 `app/state/` 内部文件）；
- 前端：若当前展示的正是被删记录，清空输入框/代码/3D/检查/徽标为空白状态；展示其他记录时不受影响；
- 测试：新增 `tests/cad/test_app_pipeline.py` 3 个用例（删除+保留 playbook、越界路径保护、未知 run_id）；
  `pytest tests/cad` → 266 passed；`node --check` 通过；临时服务验证 DELETE 返回 200、文件与索引清空、重复删除 404。

---

## Phase 9f — 清理冗余实验结果与 .scratch（2026-12-16）

- `results/` 从 357.2 MB 降到 169.7 MB：删除 28 个已失效/临时目录（旧 10 条适应集实验
  `experiment_v3`、`ablations_v3`、`experiment_v2`；旧预实验 `pre_experiment*`；旧跨族 `xfam_*`；
  `b0_probe*`/`b0_ext*`/`probe_*` 探针；`smoke_*`/`demo_smoke`/`baseline_b0`/`experiments_*`/`quickstart` 等）；
- 保留并作为论文结果的唯一来源：`experiment_clean20`（含适应目录/日志）、`clean_main`、`clean_ablations`、
  `xfam2_plate2housing`、`xfam2_housing2plate`；
- 清理前把 `clean_main`/`clean_ablations` 里指向旧目录的绝对路径改写为本地路径（否则删旧目录后
  案例复查与 `recompute_metrics.py` 会找不到工作目录）；重算指标后数值不变；
- `.scratch/` 清空（94.9 MB）；清理前把干净适应集与配置迁入 `data/curated/`：
  `hard_adapt20_{train,val}.jsonl` + `hard_adapt20_config.json`、`xfam2_*` 适配/测试集与配置；
- 文档与代码中的旧路径引用同步更新（`app/pipeline.find_seed_playbook`、各脚本示例、
  `docs/APP.md`、`README.md`、`docs/EXPERIMENT_DRAFT.md`、`docs/PROGRESS.md`）。

---

## Phase 9g — 前端失败自动重试（2026-12-16）

- `app/pipeline.generate_and_adapt(..., max_attempts=3)`：最多尝试 N 次（1–8，界面 1–5）；
  每次未通过（执行失败或几何检查不满足）→ Reflector 反思 → Curator 整理 Playbook → 下一次 Generator
  同时拿到 reflection 文本与更新后的 Playbook 再生成；达到上限仍未通过才记为失败；
- 关闭「在线更新 Playbook」时仍可重试：把上次失败状态/异常/失败检查项作为简短反馈放进 Generator 的
  Reflection 槽位（不调用 Reflector/Curator）；
- 记录新增 `max_attempts` / `attempts_used` / `attempts`（每次状态、是否通过、失败项、工作目录、耗时）；
  徽标显示「尝试 k/N 次」，几何检查页列出每次尝试结果；
- 服务端 `/api/generate` 接受 `attempts`（默认 3，限制 1–8）；界面新增「尝试上限」下拉（默认 3）；
- 测试：mock 生成器/反思/整理验证重试与上限（3 个用例 + hint 单测）→ `pytest tests/cad` 全绿；
  临时服务实测 `attempts=2` 的请求 `attempts_used=1/2`；
- 后端适应阶段行为（ACE `_train_single_sample`）：失败时 `for round in range(max_num_rounds)`：
  每轮 Reflector → 用 reflection 再生成同一案例；之后（`step % curator_frequency == 0`）Curator 整理；
  再对同一样本做一次 post-curator 生成（记录用）后进入下一条。实验的适应命令设 `--max_num_rounds 1`、
  `--curator_frequency 1`，即每个失败样本先做 1 轮「反思→重生成」，再整理 Playbook，然后进入下一条。

---

## Phase 9h — 前端「实验案例」页面（2026-12-16）

- 新增 `/experiments` 页面（`app/static/experiments.html / experiments.css / experiments.js`）及后端
  `app/experiments.py`；默认界面顶栏新增「实验案例」按钮；
- 后端接口：`GET /api/experiments`（运行列表）、`/api/experiments/cases?run=…`、`/api/experiments/case?run=…&task_id=…`、
  `/api/experiments/file?run=…&task_id=…&exec=N&name=…`、`/api/experiments/gt?task_id=…&name=…`；
- 每个案例展示：任务自然语言描述、GT 约束、**模型程序/网格 vs GT 参考程序/网格**（GT 由
  `metadata.family + generator_params` 通过 `scripts/generate_tasks.py` 重建并缓存到 `app/state/cache/gt/`）、
  每次生成的检查（expected vs actual）、失败原因（status / failure_type / 异常 / failed_checks）；
- 适应案例带多次生成（初始/反思后/整理后）切换；经验总结从 `detailed_llm_logs` 解析 Reflector 的
  observations/lessons 与 Curator 的 operations；eval_only 案例显示本次生成引用的 Playbook 条目
  （按 `run_config.initial_playbook_path` 解析，`clean_main/clean_ablations` 回退到 `experiment_clean20`）；
- 只读：不写 `results/`；模型 STL 缓存 `app/state/cache/exp/`，GT 缓存 `app/state/cache/gt/`；
- 修正：任务 id 在日志中的匹配（日志为 JSON 字符串，引号被转义）、缺少 model.step 时不返回 STL URL；
- 测试：`tests/cad/test_experiments_page.py` 4 个用例；`pytest tests/cad` → 274 passed；
  临时服务验证全部接口与页面资源返回 200、GT/模型 STL 均可取；`node --check` 通过；
- 文档：README、docs/APP.md 同步。

---

## Phase 9i — 刷新应用默认种子 Playbook（2026-12-17）

- 发现 `app/seed/` 仍是旧 v3 B4 r3 的 19 条快照，与当前 clean20 B4 适应结果不一致；
- 用 `results/experiment_clean20/B4/r1/adapt/.../final_playbook.txt` 及同目录 `playbook_meta.jsonl`、
  `playbook_audit.jsonl` 刷新 `app/seed/`（35 条）；clean 测试集上 B4 r1 为 27/28；
- GitHub 新 clone（无 `results/`）首次启动回退至 `app/seed/`，因此开箱即带 clean20 B4 的初始经验；
  本地有 `results/` 时 `find_seed_playbook()` 仍优先用 `results/...`（当前 r2，32 条），`--reseed` 行为不变；
- 文档：README、docs/APP.md、本文件同步种子条数与来源；
- 验证：仅有 `app/seed/` 的临时 clone 目录下 `ensure_state` 可复制出 35 条 playbook + 35 行 meta + audit；
  `pytest tests/cad/test_app_pipeline.py` 通过。

---

## Phase 9j — FutureCAD-50 warm-start B4 实验与应用默认 Playbook 更新（2026-12-17）

### 数据

- `data/FutureCAD/FutureCAD.jsonl`：用户从 FutureCAD（Li et al., 2026；CC BY 4.0）手工筛选的 50 条，已改写为标准 CadQuery；
- `scripts/import_futurecad.py`：`__import__('copy').deepcopy(...)` → `import copy` + `copy.deepcopy(...)`（`cadkit/sandbox.py` 允许 `copy`），
  追加 `result = model`；沙箱执行参考程序、从参考几何派生 constraints、并把参考程序存进私有 `metadata._reference_program`；
  **50/50 kept**（48 单实体 + 2 双实体 `fc-0005`、`fc-0030`）；
- 修复 `cadkit.features.derive_hole_spec` 近等直径孔分组：旧分组在 validator 的 `|d − d_group| ≤ 0.05` 匹配下重叠，
  导致 `fc-0000`、`fc-0017` 参考几何自检失败；现在合并重叠组（混合通/盲时去掉 through），50/50 参考程序通过自身约束；
- `scripts/make_futurecad_split.py`：seed 20261217，**25 train / 5 val / 20 test**；3 个 strata：
  arc_heavy 17 (8/2/7)、revolve_other 6 (3/1/2)、prismatic 27 (14/2/11)；近重复组 `fc-0002/fc-0003`、
  `fc-0007/fc-0008` 固定在 train；两个双实体 `fc-0005`→train、`fc-0030`→test；manifest `data/curated/futurecad_split_manifest.json`。

### 实验

- **Warm start**：初始 playbook = `app/seed/` 的 clean20 B4 r1 final_playbook（35 条）+ meta/audit，复制到 adapt 目录；
  不使用 `app/state/` 的在线 39 条；
- `scripts/run_experiment.py` 新增 `--initial-playbook`（复制 meta/audit + 给 adapt 传 `--initial_playbook_path`）；
- **warm-start bug 修复**：ACE 固定 `next_global_id = 1`，从非空 playbook 继续时会复用旧 id（第一次 r1 跑到一半发现 10 个重复 id，已终止）；
  `eval/cad/run.py` 新增 `next_global_id_after`，从初始 playbook 最大 id 继续编号；修复后重新跑 r1、r2（最终 77/79 条均无重复）；
- 设置：B4 完整方法（evolved + evidence + constraints、reflection+curator），`max_tokens=16384`、`max_num_rounds=1`、
  `curator_frequency=1`、`num_epochs=1`、`playbook_token_budget=80000`、temperature 0、deepseek-flash high；2 个独立重复；
  目录 `results/futurecad_b4/B4/r{1,2}/(adapt|eval)`；旧 `results/` 未动；
- 适应：r1 44 executions / 28 graded_correct → final playbook **77** 条（新增 42）；r2 45 / 24 → **79** 条（新增 44）；
  adapt tokens（prompt/completion）r1 1,149,222 / 748,580，r2 1,165,367 / 789,142。

### 测试结果（20 条测试任务，warm-start B4 only，无对照）

| repeat | constraint satisfaction | execution success | valid shape |
|---|---|---|---|
| r1 | 7/20 = 0.350 | 0.350 | 0.350 |
| r2 | 5/20 = 0.250 | 0.350 | 0.350 |

- 分层：arc_heavy 0/7（两重复）、revolve_other 0/2（两重复）、prismatic r1 7/11、r2 5/11；
- 两重复均有 13/20 `syntax_error`：r1 为 13 个空响应（推理用尽 16384 token 上限）；r2 为 12 个空响应 + 1 个非空但含字面 `\n` 的坏程序；
  **16k 响应上限是该预算下的主要瓶颈**（Web 默认 32k 未用于本实验）；r2 另有 2 个约束失败（fc-0036 dimension_mismatch、fc-0049 unexpected_solid_count）；
- 结果文档 `docs/RESULTS_FUTURECAD.md`（由 `scripts/build_futurecad_results.py` 从产物生成）；README、APP 文档同步。

### 应用更新

- `app/state/` 与 `app/seed/` 的 playbook.txt / meta / audit 均替换为 `results/futurecad_b4/B4/r1/adapt/.../final_playbook.txt`（77 条）；
  旧 39 条在线版仅备份在 `.scratch/app_state_online_backup_20261217/`（未提交），按用户要求弃用；
- `app/pipeline.find_seed_playbook()` 改为优先 `app/seed`（其次才是 results），否则本地 `--reseed` 会退回旧 clean20 B4；
- 验证：临时 server `/api/playbook` entries_total=77；`/api/experiments` 列出 futurecad_b4 r1/r2 adapt+eval（共 41 个 run）；
  fc-0009 案例 GT 可用（GT 与模型 STL 同大小），旧 clean_main 28 条仍可看；
- `app/experiments.py` 的 `ensure_gt` 支持从 `metadata._reference_program` 重建 GT（导入任务）；README/APP 说明；
- 测试：`pytest tests/cad` → **280 passed**；新增 experiments page 2、features 1、sandbox 1、run_wiring 1、app_pipeline 1 个测试。

---

## Phase 9k — FutureCAD 32k 响应预算的 eval_only 诊断（2026-12-17 晚）

- 应要求：用同一个 r1 final Playbook（77 条；sha256 `5D026B…EA74`，与 `app/seed/playbook.txt` 一致）只跑 20 条 FutureCAD 测试集，
  `max_tokens=32768`，与 16k 结果并列展示；
- 目录 `results/futurecad_b4_32k/B4/r1/eval`（**eval_only**，没有 adapt 目录）；`run_config` 的 `initial_playbook_path` 指向
  `results/futurecad_b4/B4/r1/adapt/ace_run_20261217_194659_generated_offline/final_playbook.txt`；
  20 次 generator 调用，prompt 317,169 tokens，completion 428,767 tokens；
- 结果：constraint satisfaction **7/20 = 0.350**（与 16k r1 相同），execution success **8/20 = 0.400**（16k r1 0.350），
  valid shape 0.400；by_status `syntax_error 12 + success 8`；by_failure_type `syntax_error 12 + dimension_mismatch 1`；
  **仍有 12/20 空响应**（推理耗尽 32768 上限）；
- 分层：arc_heavy 0/7、revolve_other 0/2、prismatic 7/11（与 16k r1 相同）；逐任务只有两处变化：
  `fc-0018` fail→pass，`fc-0016` pass→dimension_mismatch；其余同 16k r1；
- 结论：在同一个 r1 final Playbook 上把预算从 16k 提到 32k **没有提高约束满足率**，空响应仍 12/20；
  该 32k 结果是 **post-hoc eval_only 诊断**，不是预注册实验、没有适应、不替代 16k 的两次重复结果；
- 文档：`docs/RESULTS_FUTURECAD.md` 增加 budget comparison 表，per-stratum / per-task 列加入 32k；
  `scripts/build_futurecad_results.py` 支持读取 32k 结果（路径 `results/futurecad_b4_32k/B4/r1/{eval,metrics.json}`）；
- 实验案例页自动列出 `futurecad_b4_32k/B4/r1/eval`（GT 可用，fc-0009 仍通过）。

---

## 待确认事项

1. **外部数据许可**：Text-to-CadQuery 为 CC BY-NC-SA 4.0，仅非商业研究、派生数据需同许可分享。
2. **上游同步**：`git remote add upstream https://github.com/ace-agent/ace.git`（需要网络）。
3. **预算**：中等难度筛选（~300 次）+ 外部探针（~90）+ 预实验（~150）≈ 550 次；全量矩阵另需 ~800–1200 次。
4. **模型选择**：若中等难度仍难以造出，考虑把生成侧 `reasoning_effort` 降到 `low`（B0–B4 统一），以在固定数据集上获得 30–50% 的基线通过率；这会改变"思考预算"这一控制变量，需在论文中明确声明。
