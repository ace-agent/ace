# ACE4CAD：基于 ACE 的 CAD 领域上下文演化智能体科研计划书

> **用途**：本文件用于指导后续 AI 编程助手逐步完成 ACE 的 CAD 领域适配。请将它作为项目长期路线图，而不是一次性让 AI 重写代码的需求文档。
>
> **项目现状**：已 fork 官方仓库至 `https://github.com/yinchangguwang/ace4cad` 并 clone 到本地。本文已核对该 fork 当前公开的 `README.md`、`EXTENDING_ACE.md` 和 `pyproject.toml`。本地工作区、具体 commit、Python 环境和未提交改动仍需由后续 AI 在本机检查。
>
> **总体建议**：保留 ACE 的 Generator–Reflector–Curator、Playbook 和 Delta Update 核心；新增 CAD 任务适配层、CAD 程序执行器和几何验证器。第一版推荐 **CadQuery + OCP（Open CASCADE Technology 的 Python 绑定）**，先完成参数化 CAD 程序生成、执行、验证和经验更新闭环。

---

## 1. 研究定位与目标

### 1.1 不只是“让 ACE 会生成 CAD”

ACE 的核心价值在于让 Agent 通过 Generator 执行任务、Reflector 提炼经验、Curator 生成局部 Delta 更新，使 Playbook 持续积累和整理策略。CAD 领域适配的重点应是：**让上下文经验与可计算的几何证据建立联系**。

普通文本 Agent 可以从“任务成功/失败”中总结经验；CAD Agent 还可以从几何内核中获得客观反馈，例如：

- Shape 是否为空、是否有效；
- 是否生成预期数量的 Solid；
- 包围盒、体积、表面积、质心等几何属性；
- 面、边、顶点数量及几何类型分布；
- Fillet、Chamfer、Boolean、Extrude、Cut 等操作是否成功；
- 尺寸、孔位、孔径、相对边/面距离等设计约束是否满足；
- STEP 导出、重新导入后几何是否保持一致。

因此，项目的关键闭环是：

**自然语言 CAD 任务 → Generator 生成建模计划/程序 → CAD 内核执行 → 几何验证器输出证据 → Reflector 基于证据反思 → Curator 更新 CAD Playbook → 后续任务检索并复用经验。**

### 1.2 第一阶段研究范围

建议先聚焦两个任务层级：

**MVP-A：参数化 CAD 程序生成与几何验证（首选）**
- 输入自然语言需求和可选结构化约束；
- Generator 输出分段 CadQuery Python 程序；
- Executor 在隔离环境中执行程序；
- Validator 检查形状有效性、实体数量、尺寸与任务约束；
- Reflector/Curator 根据证据提炼并更新经验。

**MVP-B：特征操作失败诊断与恢复（第二阶段）**
- 重点研究圆角、倒角、布尔切除等容易失败的操作；
- 记录目标边/面选择条件、操作参数、异常、操作前后几何变化；
- 让 Playbook 积累可迁移的失败模式和恢复策略。

**暂缓：复杂 STEP/PRT 特征历史重建**。STEP 通常表达最终几何/拓扑，并不保证保留原 CAD 的完整参数化特征历史；PRT 特征树访问又依赖具体 CAD 软件及接口。它可以作为后续应用方向，但不适合作为第一个闭环的唯一任务。

### 1.3 研究问题（待实验验证）

- **RQ1**：ACE 的上下文演化机制迁移到 CAD 后，是否比无记忆 Agent、静态提示词和简单历史经验检索更能提升建模成功率？
- **RQ2**：将几何内核验证报告加入 Reflector，能否减少错误经验写入 Playbook？
- **RQ3**：将经验结构化为设计规则、建模策略、边/面选择策略、失败模式和恢复策略，是否更利于跨任务复用？
- **RQ4**：Delta 更新、去重、Helpful/Harmful 反馈和适用范围维护，如何影响 Playbook 长期质量？

这些是研究假设，不是 ACE 原论文已经证明的 CAD 结论。

---

## 2. 几何内核选型

### 2.1 推荐方案：CadQuery + OCP

**建议第一版以 CadQuery 作为建模 API，以 OCP/Open CASCADE 作为底层几何与拓扑能力来源。**

- **CadQuery**：Python 参数化 CAD 建模库，适合让 LLM 生成可读、可执行、可分段的建模程序；支持 Workplane、草图、拉伸、切除、圆角、倒角、布尔操作和 STEP 输出。
- **OCP**：CadQuery 项目提供的 Open CASCADE Python 绑定。需要更底层地访问 B-Rep Shape、拓扑实体、曲面/曲线、形状检查等能力时使用。
- **Open CASCADE Technology（OCCT）**：实际执行 B-Rep 几何和拓扑运算的几何内核。

这样分工比较清楚：CadQuery 负责“如何方便地建模”，OCP/OCCT 负责“如何检查和分析几何”。第一阶段不要同时引入 FreeCAD、build123d、pythonOCC 等多个封装层，避免对象转换、版本冲突和调试成本。

### 2.2 候选方案比较

| 技术 | 定位 | 优势 | 代价/限制 | 本项目建议 |
|---|---|---|---|---|
| **CadQuery** | Python 参数化建模 API | 程序可读性好；适合 LLM 生成；支持 STEP | 深层拓扑操作时需访问底层对象 | **MVP 主建模接口** |
| **OCP** | OCCT Python 绑定 | 可访问 B-Rep、拓扑、几何算法和检查 API | API 较底层，需要学习 OCCT 概念 | **MVP 验证接口** |
| FreeCAD Python API | 完整 CAD 平台与参数化文档系统 | 特征树、GUI、STEP 导入导出和生态 | 无头运行、Python/版本兼容需单独评估 | 后续处理特征树或 GUI 时接入 |
| build123d | 基于 OCCT 的 Python CAD 库 | Pythonic，适合程序化建模 | 与 CadQuery 是不同 DSL，第一版并用会增加复杂度 | 后续作为对照或替代方案 |
| pythonOCC-core | OCCT Python 绑定方案 | 可直接使用 OCCT 能力 | 与 OCP 不宜无必要地双栈使用，需核对版本 | 仅在已有代码依赖时考虑 |

### 2.3 为什么不让 LLM 自己判断几何是否正确？

“代码运行成功”不等于“几何正确”；“STEP 文件写出成功”不等于“导出的模型符合设计意图”；圆角函数未报错也不等于选中了正确的边。LLM 可以解释报告、提出排查假设，但几何事实必须由确定性代码和 CAD 内核计算。

### 2.4 几何验证分层

**Level 0：执行状态**
- 程序退出码、异常、超时、运行时长、输出文件是否存在。

**Level 1：形状有效性**
- Shape 是否为空；
- OCCT Shape validity 检查；
- Solid 数量是否符合预期；
- 是否意外生成 Compound/多个实体；
- 包围盒是否有限且合理。

**Level 2：几何与拓扑统计**
- 包围盒尺寸、体积、表面积、质心；
- Face/Edge/Vertex 数量；
- 面类型和边曲线类型统计；
- 必要时统计局部曲率等特征。

**Level 3：任务约束检查**
- 孔径、孔深、孔位、壁厚、圆角半径；
- 孔轴方向、贯穿状态；
- 相对基准边/面距离；
- 同轴、对称、平行、垂直等关系。

**Level 4：与 Ground Truth 比较**
- 体积相对误差、包围盒误差；
- 对齐后的表面距离、Hausdorff 距离或近似采样指标；
- 关键截面/关键区域误差；
- 拓扑指标作为辅助，不应单独代表几何相似性。

先完成 Level 0–2，再逐步实现 Level 3–4。不要把体积误差作为唯一奖励。

### 2.5 坐标系与约束评估

对“距右边缘 5 mm 打孔”这类任务，必须明确“右边缘”相对于哪个模型坐标系、基准面和方向。建议同时报告：

1. **设计坐标系下的误差**：检验位置和设计约束；
2. **刚体对齐后的形状误差**：可选，用于评估形状本身；
3. **单项约束误差**：孔中心到指定边/面的距离、孔径等。

不要默认允许尺度对齐，因为它可能掩盖尺寸错误；也不要只比较世界坐标下的孔中心坐标，否则可能误判相对约束正确的模型。

---

## 3. 官方 ACE 仓库现状与修改原则

### 3.1 已核对的官方代码结构

你 fork 的仓库来自官方 ACE，README 与 `EXTENDING_ACE.md` 描述的是较早的目录组织（根目录 `finance/`、无 `ace_batch.py`），与本地实际不一致。

**2026-12-10 已按本地 `feature/cad-mvp`（commit `82709de`）核对，真实结构如下（与文档旧描述不同，以本节为准）：**

```text
ace/
  core/
    generator.py
    reflector.py
    curator.py
    bulletpoint_analyzer.py
  prompts/
    generator.py
    reflector.py
    curator.py
  ace.py                 # ACE 编排器：offline / online / eval_only
  ace_batch.py           # ACEBatch：ComBEE 批处理版编排器（官方新增，文档未提及）
  __init__.py

eval/
  finance/
    data_processor.py
    run.py
    data/*.jsonl
  mind2web/
  mind2web2/

llm.py
logger.py
playbook_utils.py
utils.py
pyproject.toml
uv.lock
EXTENDING_ACE.md
docs/                    # 计划书与本项目文档（当前未纳入 git 跟踪）
tests/                   # 当前不存在，Phase 1 新建
```

注意：任务目录是 **`eval/<task>/`**，不是根目录下的 `finance/`；`EXTENDING_ACE.md` 与 README 里的 `finance/` 写法已过时。`eval/finance/run.py` 把配置路径写死为 `./eval/finance/data/sample_config.json`，因此必须在仓库根目录用 `python -m eval.finance.run` 运行。

完整调用链、数据契约与接入点见 `docs/ACE_CODEBASE_MAP.md`。

README 的扩展说明指出，增加新任务通常需要：准备数据、实现 `DataProcessor`（包括 `process_task_data()`、`answer_is_correct()`、`evaluate_accuracy()`）、创建训练脚本，并按需定制 prompts。ACE 的通用评估编排由 `utils.py` 中的复用工具承担。因此，**优先按官方扩展接口接入 CAD task，而不是重写 ACE 主框架**。

`pyproject.toml` 当前声明 Python `>=3.10`，依赖包括 `faiss-cpu`、`openai`、`together`、`sambanova`、`python-dotenv`、`scikit-learn`、`sentence-transformers` 和 `tiktoken`。CadQuery/OCP 尚未列入这份依赖清单。不要未经兼容性测试就把 CAD 依赖直接加进主环境。

**2026-12-10 实测补充（详见 `docs/BASELINE.md`）**：本地使用 conda 环境 `cad_agent`（Python 3.11.18），已安装 `cadquery 2.8.0`、`cadquery-ocp 7.9.3.1.1`、`openai`、`tiktoken`、`python-dotenv`、`pytest`，`import ace` 与 CadQuery/OCP 几何检查均通过。缺失的只有 `faiss-cpu` / `scikit-learn` / `sentence-transformers`（仅 `--use_bulletpoint_analyzer` 去重功能需要）以及 `together` / `sambanova`（仅当选这两家 provider）。因此 **ACE 与 CAD 可以共用同一个 conda 环境**，无需改动 `pyproject.toml`。仓库 `.python-version` 写的是 3.12，但该环境 3.11 满足约束，无需对齐。

### 3.2 修改原则

1. 保留 Generator–Reflector–Curator 的角色分工。
2. 尽量复用 ACE 的 LLM client、Playbook 管理、Delta 更新、Helpful/Harmful 计数和评估流程。
3. 优先新增 CAD task adapter、CAD tools、CAD prompts 和 CAD validator。
4. 不要复制一套独立的 ACE，也不要在第一版迁移到 LangGraph 等其他 Agent 框架。
5. 不要将 CAD 专用知识硬编码到所有任务共享的全局 Prompt 中。
6. 保留官方 ACE 通用任务和实验能力，CAD 适配应尽量模块化。

### 3.3 建议的开发分支

在本地仓库先执行：

```bash
git status
git remote -v
git branch --show-current
git log --oneline -8
```

确认 `origin` 指向自己的 fork，工作区状态清楚。若尚未配置官方上游仓库，可执行：

```bash
git remote add upstream https://github.com/ace-agent/ace.git
git fetch upstream
git switch -c feature/cad-mvp
```

若 `upstream` 已存在，不要重复添加。开发前保留可回滚的基线 commit。

---

## 4. 推荐的 CAD 扩展模块

以下是**逻辑模块建议**，实际文件名按本地仓库组织调整：

```text
cadkit/                    # 新增：纯几何核心，不 import 任何 LLM / ACE 代码
  __init__.py
  task_schema.py           # CAD task、约束、单位、坐标系定义 + ACE 样本映射 ✅
  executor.py              # CAD 程序执行编排 + 父进程评分 ✅
  sandbox.py               # AST 白名单 + 子进程/目录/环境隔离 ✅
  runner.py                # 子进程内的受信入口（exec → STEP → 检查）✅
  step_io.py               # STEP 导入导出 + round-trip 校验 ✅
  geometry_inspector.py    # 几何与拓扑统计 ✅
  validator.py             # 形状有效性和约束检查 ✅
  comparison.py            # 与 GT 比较，后续实现（Phase 6/7）
  evidence.py              # 标准化验证报告（schema + 序列化）✅
  playbook_schema.py       # CAD 经验条目结构（Phase 5）

eval/cad/                  # 新增：ACE 适配层，依赖 cadkit
  data_processor.py        # DataProcessor 三方法 + CAD 执行/验证/证据缓存
  run.py                   # 训练/评测入口（仿 eval/finance/run.py）
  prompts/cad_generator.py # CAD Generator prompt（通过实例注入，不改全局 prompt）
  prompts/cad_reflector.py # CAD Reflector prompt（区分事实/假设/经验）
  data/*.jsonl             # CAD 任务集
```

**相对原草案的两点调整（2026-12-10 确定）**：

1. **不把几何核心放在 `ace/cad/`**。放进 `ace/` 会导致 `import ace` 连带 `openai` 等 LLM 依赖进入 Phase 2 的 CAD 子进程；而 `cadkit/` 保持零 LLM 依赖，可被 `eval/cad`、独立脚本、测试和沙箱子进程复用，依赖方向是 `eval/cad → cadkit`，ACE 核心零改动。
2. **CAD prompt 不写进 `ace/prompts/`**。官方 prompt 被 finance/mind2web 共用，改它会污染其他任务（违反 §3.2 第 5 条）。改为在 Phase 3 给 `ACE.__init__` 增加可选的 `generator=/reflector=/curator=` 实例注入参数，CAD 用子类注入自己的 prompt。

**最小核心改动清单（Phase 3/4 实施，现在只登记）**：

- `ace/ace.py:33`：`ACE.__init__` 增加可选 `generator/reflector/curator` 参数，传入则使用传入实例，不传保持默认（向后兼容）。
- `ace/ace.py:515,560` 与 `ace/ace_batch.py:535,579`：`environment_feedback` 目前写死为固定句子，改为经由 `utils.build_environment_feedback(data_processor, ...)` 生成；`data_processor` 未提供该方法时回退原字符串。这是几何证据进入 Reflector 的唯一通道。

### 4.1 ACE 各模块如何适配

| ACE 模块 | CAD 领域适配 | 需要注意 |
|---|---|---|
| DataProcessor / Task Adapter | 读取 CAD 指令、约束、参考模型路径和元数据 | 明确单位、坐标系、容差和 GT 可用性 |
| Generator | 输出计划、分段 CadQuery 代码和预期检查项 | 代码与预期值分开；不可把预期结果当作实际结果 |
| Executor | 执行 CAD 程序、导入/导出 STEP、收集日志 | 子进程隔离、超时、工作目录限制 |
| Validator | 调用 CadQuery/OCP 检查几何 | 由确定性代码计算实际值 |
| Reflector | 联合分析需求、轨迹、异常和验证报告 | 区分观察事实与失败原因假设 |
| Curator | 生成 CAD Playbook 的 Delta Items | 每条经验需包含适用条件和证据 |
| Playbook | 保存 CAD 策略、失败模式和恢复策略 | 尽量兼容 ACE 原有条目/合并逻辑 |
| Evaluation | 评估执行成功率、几何有效率、约束满足率和成本 | 固定测试集和预算，做消融实验 |

---

## 5. CAD Playbook 设计

### 5.1 建议的知识类别

- `design_rule`：设计规范、尺寸、公差和工艺规则；
- `modeling_recipe`：建模步骤模板；
- `feature_strategy`：孔、槽、凸台、圆角、倒角、阵列等操作策略；
- `selection_strategy`：目标面/边的稳定选择方法；
- `failure_pattern`：异常、失败条件和失败现象；
- `recovery_strategy`：参数调整、操作拆分、顺序调整和回退策略；
- `kernel_knowledge`：内核 API 行为、版本差异和已知限制；
- `validation_rule`：特定任务需要执行的检查；
- `case_memory`：经过验证的历史案例。

### 5.2 每条 CAD 经验建议包含

```json
{
  "id": "CAD-FILLET-001",
  "type": "feature_strategy",
  "title": "对规则棱柱的目标竖直边执行等半径圆角",
  "content": "先根据方向和几何属性筛选候选边，检查候选数量，再执行圆角；执行后检查 Shape validity 和 Solid 数量。",
  "applicability": {
    "operations": ["fillet"],
    "geometry": ["orthogonal_prismatic_body"],
    "preconditions": ["target_edges_identified"]
  },
  "evidence": {
    "task_id": "example-001",
    "validator_checks": ["shape_valid", "solid_count"],
    "result": "passed"
  },
  "confidence": 0.8,
  "helpful": 2,
  "harmful": 0,
  "source": "agent_reflection",
  "kernel": "CadQuery/OCP",
  "version": 1
}
```

**格式约束（2026-12-10 实测，必须遵守）**：ACE 的 Playbook 条目只有一种行格式 `[<slug>-<5位数字>] helpful=N harmful=M :: 内容`，`Generator._extract_bullet_ids_regex` 用正则 `\[([a-z]{3,}-\d{5})\]` 抽取 bullet id，**要求 slug 至少 3 个小写字母**。slug 由 `utils.get_section_slug` 从分节名生成，不在映射表里的分节名走「各单词首字母拼接」规则。因此若把 §5.1 的知识类别直接当分节名，会得到 `design_rules → dr`、`failure_patterns → fp`、`kernel_knowledge → kk` 这类 2 字母 slug，Generator 引用的 bullet id 全部抽不到，Reflector 永远拿不到「使用过的条目」，helpful/harmful 机制直接失效。

**对策（二选一）**：

1. 分节名统一加 `CAD_` 前缀，让缩写达到 3 位：`CAD_DESIGN_RULES → cdr`、`CAD_MODELING_RECIPES → cmr`、`CAD_FEATURE_STRATEGIES → cfs`、`CAD_SELECTION_STRATEGIES → css`、`CAD_FAILURE_PATTERNS → cfp`、`CAD_RECOVERY_STRATEGIES → crs`、`CAD_KERNEL_KNOWLEDGE → ckk`、`CAD_VALIDATION_RULES → cvr`、`CAD_CASE_MEMORY → ccm`。
2. 或在 `utils.get_section_slug` 的 `slug_map` 中显式登记 CAD 分节名（改动官方文件，需评估对其他任务的影响）。

推荐方案 1：零改动官方代码。

这是研究设计草案，最终字段要与 ACE 现有 Playbook schema 协调，不能擅自破坏原格式。

每条经验应回答：适用场景、前置条件、建议操作、理由、禁用条件、验证证据、来源任务、内核版本，以及被验证为 Helpful/Harmful 的次数。建议区分“候选经验”和“稳定经验”：一次偶然成功或失败不应直接形成无条件通用规则。

---

## 6. 核心研究方向：Geometry-Grounded Reflection

### 6.1 基本思想

将 CAD 内核输出的几何验证报告作为 Reflector 的一等输入。Reflector 不只读自然语言任务和执行轨迹，还要对照机器生成的几何事实提炼经验。

```text
CAD task
  -> Generator: plan + CadQuery program
  -> Executor: run program and capture trace
  -> Validator: calculate geometry evidence
  -> Reflector: analyze task + trace + evidence
  -> Curator: propose local Delta updates
  -> ACE merge/dedup/prune
  -> Updated CAD Playbook
```

### 6.2 验证报告示例

```json
{
  "task_id": "hole-offset-001",
  "execution": {"status": "success", "exception": null},
  "shape": {
    "is_null": false,
    "is_valid": true,
    "solid_count": 1,
    "volume": 18432.5,
    "bbox_mm": {"x": [0, 60], "y": [-20, 20], "z": [0, 10]}
  },
  "constraints": [
    {
      "name": "hole_diameter",
      "target": 6.0,
      "actual": 6.0,
      "tolerance": 0.01,
      "passed": true
    },
    {
      "name": "distance_to_right_edge",
      "target": 5.0,
      "actual": 5.0,
      "tolerance": 0.1,
      "passed": true,
      "reference": "right_side_face"
    }
  ]
}
```

以上数值仅为格式示例。真实 `actual` 值必须由 Validator 计算，不允许让 LLM 自己编造。

### 6.3 反思输出要区分事实与假设

建议 Reflector 输出结构包括：

- `observations`：直接来自日志和验证器的事实；
- `hypotheses`：可能的失败原因；
- `lessons`：候选可复用经验；
- `recommended_delta`：建议写入 Playbook 的局部更新；
- `evidence_refs`：支持该结论的报告字段/日志位置；
- `confidence`：反思置信度。

对无证据引用、与验证报告矛盾、缺少适用条件或仅由单次偶然结果支持的经验，应拒绝写入稳定 Playbook，或先标记为候选项。

### 6.4 可检验的研究假设

相较于只使用文本轨迹的 ACE-style Reflection，几何证据驱动反思可能减少错误经验、改善圆角/倒角失败诊断、提升相似任务成功率并降低无效重试。必须用对照和消融实验验证，不能预设为结果。

---

## 7. 开发路线图

### Phase 0：仓库盘点与基线保护（约 0.5–1 天）✅ 已完成（2026-12-10）

**目标**：理解本地 ACE 代码，确认可运行基线。

任务：
1. 检查 Git remotes、分支、commit、工作区；
2. 阅读 README、`EXTENDING_ACE.md`、`pyproject.toml`；
3. 定位 Generator、Reflector、Curator、Playbook、Delta 更新、LLM client 和任务入口；
4. 跑通官方最小示例或测试；
5. 记录 Python、依赖、模型服务和运行配置；
6. 输出真实调用链图。

交付：`docs/ACE_CODEBASE_MAP.md`、`docs/BASELINE.md`。✅ 已交付，另追加 `docs/PHASE1_PLAN.md`、`docs/PROGRESS.md`。

验收：能说明一次任务如何从输入经过 Generator/Reflector/Curator 并更新 Playbook；官方示例可运行或已定位阻塞原因。
✅ 调用链已画出（见 `docs/ACE_CODEBASE_MAP.md` §3）；官方示例**未跑通**，阻塞原因已定位：本地无 `.env`、无任何 LLM API key。

### Phase 1：独立 CAD 几何验证原型（约 1–2 天）✅ 已完成（2026-12-10）

**目标**：暂时不接 ACE，先验证 CadQuery/OCP 能否在本地稳定工作。

任务：
1. 建立独立 CAD Python 环境；
2. 创建 box、孔、槽、凸台和圆角示例；
3. 导出 STEP 并重新导入；
4. 实现 Shape validity、Solid count、bbox、volume、area、Face/Edge 统计；
5. 为空 Shape、圆角失败、无效参数和多个 Solid 编写测试。

交付：CAD 最小示例、验证器模块、自动化测试和 JSON 验证报告。
✅ 已交付 `cadkit/`（geometry_inspector / step_io / validator / evidence）与 `tests/cad/`，`pytest tests/cad` → 33 passed。

验收：同一输入重复运行结果稳定；验证值由内核/确定性代码生成；STEP round-trip 可用。
✅ 已满足：重复检查结果逐字节一致；数值全部来自 BRepGProp/Bnd_Box/BRepCheck/TopExp；box/fillet/hole 三种形状 STEP round-trip 体积相对误差 < 1e-6。
⚠️ 未做「槽/凸台」示例（Phase 2 的任务集里补，因为它们属于任务而非内核能力验证）。

### Phase 2：CAD Task Schema 与 Executor（约 1–2 天）✅ 已完成（2026-12-10）

**目标**：定义统一 CAD 任务协议和受控执行流程。

建议任务字段：`instruction`、`units`、`coordinate_system`、`constraints`、`tolerances`、`reference_model`、`output_format`、`metadata`。

建议执行产物：
- `program.py`：生成的 CadQuery 程序；
- `model.step`：导出的几何；
- `execution.json`：退出码、异常、运行时间；
- `geometry_report.json`：验证器输出。

安全要求：不要在主 Agent 进程内直接 `exec()` 不可信代码；至少采用子进程、独立工作目录、超时、文件路径白名单和资源限制。Python 子进程不自动等于强安全沙箱；执行不可信代码时应考虑容器/操作系统级隔离，默认禁用网络和任意文件访问。

✅ 已交付（2026-12-10）：`cadkit/task_schema.py`（9 字段 + 严格校验 + ACE 样本映射）、`cadkit/sandbox.py`（AST 白名单 + 子进程隔离）、`cadkit/runner.py`（子进程受信入口）、`cadkit/executor.py`（编排 + 父进程评分），四件产物按约定命名；`examples/cad/` 4 个任务 + 4 个参考程序 + 演示脚本；`pytest tests/cad` → 91 passed，`demo_executor.py` 4/4 通过。
⚠️ 安全边界须如实声明：当前是「子进程 + AST 白名单 + 超时 + 环境隔离」，**不是**容器级沙箱；网络仅靠 AST 禁 `socket/urllib`，未做 OS 级封锁。论文与 README 里不要写成「安全沙箱」。

### Phase 3：接入 Generator（约 1–2 天）✅ 已完成（2026-12-11）

**目标**：让 Generator 生成 CAD 计划和分段 CadQuery 代码。

输出建议包括：`plan`、`segments`、`code`、`expected_checks`、`assumptions`。每段说明操作目的、依赖对象、参数和预期几何变化。单位、坐标系、基准和容差必须明确。首版只开放受限 CadQuery API 子集，逐步扩展。

详细文件级方案见 `docs/PHASE3_PLAN.md`（含 `llm.py` 透传 `extra_body`、ACE 三角色注入、CAD prompt、带缓存的 DataProcessor、`eval/cad/run.py`、20 条种子任务）。

✅ 已交付（2026-12-11）：`llm.py` 支持 `temperature`/`extra_body`；`Generator/Reflector/Curator` 支持 prompt 模板与思考参数注入；`ACE/ACEBatch` 支持实例注入并把生成设置写入 `run_config.json`；`eval/cad/{run.py,data_processor.py,prompts/cad_generator.py}`；`scripts/build_seed_tasks.py` 生成 12 条种子任务（GT 由内核计算）。
⚠️ 相对原计划的偏差：种子集先做 12 条（6/3/3）用于冒烟，Phase 6 前再扩到 20+；安全边界仍是子进程 + AST 白名单（非容器沙箱）。

### Phase 4：接入 Validator 与 Reflector（约 2–3 天）✅ 已完成（2026-12-11）

**目标**：Reflector 根据真实几何证据总结经验。

任务：
- 将执行轨迹、异常日志和几何报告作为独立输入；
- 定义失败分类；
- 让 Reflector 区分事实、假设和经验；
- 为经验提供证据引用；
- 无证据的推断不能直接晋升为稳定知识。

建议初版失败类型：`syntax_error`、`runtime_error`、`kernel_operation_failed`、`null_shape`、`invalid_shape`、`unexpected_solid_count`、`constraint_violation`、`dimension_mismatch`、`step_export_failure`、`step_roundtrip_mismatch`、`timeout`、`unknown`。

✅ 已交付（2026-12-11）：`cadkit.evidence.build_reflection_brief`（证据 brief，≤1200 tokens）、`utils.build_environment_feedback` 钩子（4 处写死字符串已替换，官方措辞逐字保留）、CAD Reflector prompt、证据校验与丢弃统计（`eval/cad/reflection.py`）、`CadReflector` 包装。
实测效果：一次真实的槽切除失败被正确诊断为「切刀只覆盖下半部分 → 盲槽而非贯穿槽」，并产出可迁移教训；2 次反思、26 observation、6 lesson、0 丢弃。
⚠️ 仍未解决：反思与 Curator 仍会写入任务特异常数（如 `23640.0`），需 Phase 5 的 applicability 与参数化机制压制。

### Phase 5：CAD Playbook 与 Curator（约 2–3 天）✅ 已完成（2026-12-11）

**目标**：增加 CAD 知识类别和可靠性元数据，同时保留 ACE Delta Update。

任务：
- 定义 CAD 条目类型和 applicability；
- 扩展 Curator 的输入输出格式；
- 保留官方确定性 merge、去重和剪枝；
- 记录证据、置信度、Helpful/Harmful 和版本；
- 设计候选知识晋升/降级规则。

不要第一版重写 Playbook 存储格式。优先兼容扩展或旁路 metadata。

详细方案见 `docs/PHASE5_PLAN.md`：9 个 `CAD_*` 分节（`cdr/cmr/cfs/css/cfp/crs/ckk/cvr/ccm`，满足 slug ≥3 字母）、sidecar `playbook_meta.jsonl`（applicability / evidence / status / parametric）、参数化检测、确定性去重与淘汰、`CadCurator` 包装。

✅ 已交付（2026-12-11）：`eval/cad/{playbook.py,curator.py,prompts/cad_curator.py}` + `configs/playbooks/cad_seed_initial.txt`；`pytest tests/cad` → 178 passed。实测：5 条经验全部落入 `CAD_*` 分节、`non_parametric_rate=0.0`、`evidence_coverage_rate=1.0`、sidecar 与 Playbook 行零漂移；`cfs-00001 helpful=1` 证明 CAD 分节 id 能被 Generator/Reflector 端到端识别。
⚠️ 仍需对照实验验证：Phase 4 的「常数泄漏」被压制是 prompt + sidecar 的共同效果，不能单独宣称是几何证据的贡献（Phase 7 的消融负责区分）。

### Phase 6：端到端闭环 Demo（约 1–2 天）✅ 已完成（2026-12-11）

**目标**：完成执行—验证—反思—更新—再执行。

示例任务：创建 60×40×10 的矩形主体，对四条竖直边做半径 3 的圆角，并在指定位置开孔。第一次执行后收集报告；Reflector 总结策略/失败原因；Curator 生成 Delta；再执行尺寸或位置不同的相似任务，观察 Playbook 是否帮助迁移。

交付：CLI 或简单 Web Demo、日志、Playbook 更新前后 diff、测试记录和演示材料。

详细方案见 `docs/PHASE6_PLAN.md`：`scripts/demo_closed_loop.py`（before/after playbook diff + 同一批 test 任务对比）、B0–B4 三开关（`--feedback-mode` / `--playbook-mode` / `--no-reflection`）、`eval/cad/metrics.py`（9 项指标）、数据集扩到 30 条（按任务族划分以便迁移实验）。

✅ 已交付（2026-12-11）：闭环 demo 跑通（adapt 产出 6 条经验，v0/v1 各 2 次执行，生成 `playbook_diff.md`）、`eval/cad/metrics.py`（12 项指标可离线重算）、`eval/cad/baselines.py`（NoOp 三角色）、三个基线开关、B1/B2 的固定规则与只读快照、数据集 30 条（15/7/8）。
⚠️ 重要负结果：两条测试任务在 **空 playbook** 下就已 100%，说明当前测试集对模型**饱和**，无法测出迁移收益。Phase 7 必须先做 B0 摸底并替换/补充饱和任务，否则实验没有区分度。

### Phase 7：对照实验与消融（约 3–5 天）⏳ 下一步

---

## 8. 数据集与实验设计

### 8.1 先构建小规模、可靠的任务基准

第一版不必依赖大型数据集。可由程序化生成、人工编写和许可允许的公开 CAD 模型组成。任务类型建议包括：

- 基础实体和草图拉伸；
- 孔、槽、凸台；
- Fillet、Chamfer；
- 多实体布尔运算；
- 阵列、镜像；
- 尺寸和相对位置约束；
- STEP 导出/导入。

每个样本至少保存：自然语言指令、结构化约束、单位/坐标系/容差、参考程序（若有）、参考 STEP、预期实体数、验证规则、难度标签、数据来源和许可证。

### 8.2 评估指标

| 维度 | 指标 | 含义 |
|---|---|---|
| 执行可靠性 | Program Execution Success Rate | 程序是否正常执行 |
| 几何有效性 | Valid Shape Rate | B-Rep 是否有效 |
| 实体结构 | Expected Solid Count Rate | Solid 数量是否符合要求 |
| 约束正确性 | Constraint Satisfaction Rate | 尺寸、孔位、相对距离等是否满足 |
| 形状相似性 | Geometric Similarity | 有 GT 时比较几何差异 |
| 经验质量 | Helpful/Harmful Rate | Playbook 经验是否真正有帮助/有害 |
| 适应能力 | Improvement Across Attempts | 后续任务相对初始表现的变化 |
| 运行成本 | LLM Calls / Tokens / Runtime / Retries | 上下文适应代价 |
| 稳定性 | Mean ± Std over seeds | 多次运行的均值与标准差 |

### 8.3 必须设置的对照组

- **B0 No Memory**：不使用 Playbook；
- **B1 Static Prompt**：将固定 CAD 规则放入提示词；
- **B2 Retrieved Notes**：检索历史经验，但不反思、不更新；
- **B3 ACE-style Text Reflection**：使用 ACE 式反思和上下文更新，但不输入几何证据；
- **B4 ACE4CAD Full**：几何证据 + CAD Playbook + Delta 更新。

可选消融：去掉 Validator、去掉 applicability metadata、去掉 Helpful/Harmful、去掉去重剪枝、仅使用文本日志。

### 8.4 实验控制与重点实验

固定模型、温度、token budget、最大重试次数、内核版本和任务集；训练/适应集与测试集分离；每个任务多次运行；保存每轮 Playbook 快照；报告均值、方差、失败类型和成本。

最重要的是**跨任务迁移实验**：先在一组圆角任务中适应，再测试未见过尺寸/位置组合的新圆角任务，比较 B0–B4 的成功率、约束满足率、调用次数和失败类型。这比只展示一个任务从失败到成功更能支持上下文经验可迁移的主张。

---

## 9. 与现有 CAD 研究的衔接

### 9.1 分段 CadQuery 程序

可以把程序组织成语义 Segment，例如：

```python
# Segment 1: create base body
result = cq.Workplane("XY").box(60, 40, 10)

# Segment 2: fillet four vertical edges
result = result.edges("|Z").fillet(3)

# Segment 3: add a boss
result = result.union(
    cq.Workplane("XY").center(-16, 0).circle(8).extrude(6)
)
```

每个 Segment 建议记录：语义名称、操作类型、上游依赖、参数、预期几何/拓扑变化、实际验证结果和是否可回滚。不要假定一条 Python 语句就严格对应一个 CAD 特征：一个语句可能触发多个内核操作，多个语句也可能共同形成一个语义特征。

### 9.2 Fillet/Chamfer 是很好的第一类难点

圆角/倒角有明确的拓扑依赖，适合研究经验学习：目标边选择可能不稳定；多边同时操作可能失败；半径过大可能不可行；操作顺序可能影响后续步骤；执行成功也不代表选中了设计意图中的边。

Validator 可记录候选边数量、边长、方向、中心/端点、相邻面类型、操作参数、异常信息，以及操作前后的 Shape validity、Solid 数量、体积和包围盒变化。Reflector 可以据此提出“分组处理”“先单边试探”“调整操作顺序”等候选经验，但必须在基准任务中验证。

### 9.3 后续扩展 STEP/PRT

后续可增加 STEP 读取、几何检查、参考模型比较、面/边统计、拓扑图、候选特征识别、圆角检测/去除/重建，以及与 FreeCAD/NX 等 CAD 系统的文件交换。要明确：STEP 通常不保留完整特征历史；若目标是恢复参数化特征树，需要独立研究特征识别和设计意图推断。

---

## 10. 风险与应对

| 风险 | 可能表现 | 应对 |
|---|---|---|
| ACE 结构与预期不同 | 文件/接口名不同 | 先画真实代码地图，不按猜测改代码 |
| CAD 依赖冲突 | CadQuery/OCP 与 ACE 环境不兼容 | 独立 CAD 环境、锁定版本、先做最小原型 |
| 生成代码不可靠 | API 误用、语法错误 | 限定 API 子集、模板和执行反馈 |
| 代码执行安全 | 访问任意文件或网络 | 子进程、容器/系统隔离、最小权限和超时 |
| 验证指标不足 | Shape 有效但设计错误 | 逐步加入结构化约束验证 |
| 拓扑命名不稳定 | 重建后边索引改变 | 基于几何属性/邻接关系/语义基准选择，不依赖固定 edge index |
| 经验污染 | Reflector 总结错误规则 | 证据引用、候选状态、多次验证和 harmful 计数 |
| Playbook 膨胀 | 重复、过时知识增多 | 复用 ACE 去重/剪枝，加入适用范围与版本 |
| 实验不公平 | 不同组预算不同 | 固定模型、token、重试次数和测试集 |
| 贡献不清晰 | 看起来只是接入 CAD 工具 | 聚焦几何证据驱动反思与经验可靠性机制 |

---

## 11. 预期研究产出

1. **工程系统**：本地可运行的 ACE4CAD，包含 CAD Executor、OCP Validator 和 CAD Playbook。
2. **数据基准**：可复现的 CAD 任务集、参考模型和几何验证脚本。
3. **方法设计**：Geometry-Grounded Reflection / Evidence-Aware CAD Context Evolution。
4. **实验结果**：与 No Memory、Static Prompt、Retrieved Notes、ACE-style Text Reflection 的对照和消融。
5. **论文**：根据实验结果确定贡献，不预先宣称性能提升。

暂定论文叙事：现有 Agent Context Adaptation 可以积累任务经验，但在 CAD 这种具有严格几何约束和可计算执行结果的领域，单纯依赖语言轨迹可能导致错误经验写入上下文。本研究探索如何将 CAD 内核产生的几何证据融入反思与上下文维护，并评估其对跨任务建模可靠性的影响。

---

## 12. 交给 AI 编程助手的协作协议

### 12.1 必须遵守的工作方式

1. 一次只推进一个 Phase，不要一次性重构整个 ACE。
2. 每次开始先检查当前仓库状态、分支、未提交修改和相关文件。
3. 修改前先阅读真实代码，说明要改哪些文件、原因、接口和数据流。
4. 每完成一个模块立即运行对应测试。
5. 不得为了通过测试删除 ACE 原有功能或跳过几何验证。
6. 新增 CAD 依赖要说明用途、版本、Python/平台兼容性。
7. 对不确定的 CadQuery/OCP API，先查当前安装版本文档或运行最小探针，不得猜函数名。
8. 示例 JSON 中的值只是格式示意，不能当作真实计算结果。
9. 每阶段更新 `docs/PROGRESS.md`，记录完成项、文件变更、测试结果、问题和下一步。

### 12.2 AI 每次指导的固定输出格式

1. 当前阶段与目标；
2. 仓库现状检查（实际文件路径、类/函数和已有实现）；
3. 本次要解决的问题；
4. 设计方案与数据流；
5. 逐文件修改步骤；
6. 完整代码或精确 diff；
7. 运行命令（优先 Windows PowerShell）；
8. 预期输出；
9. 测试与验收标准；
10. 常见错误与排查；
11. 更新进度记录；
12. 下一步建议。

### 12.3 AI 不得做的事

- 不得虚构本地仓库文件、类、函数或配置项；
- 不得未经确认替换 ACE 核心架构；
- 不得在第一阶段同时引入多个 CAD 内核/建模 DSL；
- 不得让 LLM 编造几何验证数值；
- 不得把“代码执行成功”当成“CAD 设计正确”；
- 不得在主进程直接执行未经信任的生成代码；
- 不得在没有对照实验时宣称优于 ACE；
- 不得把 CAD 经验硬编码进所有任务共享的全局提示词；
- 不得删除官方 ACE 通用任务和实验能力。

### 12.4 给 AI 的第一条启动指令

```text
请先阅读《ACE4CAD：基于 ACE 的 CAD 领域上下文演化智能体科研计划书》，暂时不要修改任何代码。

我已经 fork 并 clone 了官方 ACE 仓库。请检查当前本地仓库的真实状态：
1. 输出 git remote、当前 branch、最近 commit、工作区状态；
2. 阅读 README、EXTENDING_ACE.md、pyproject.toml、项目入口和测试；
3. 定位 Generator、Reflector、Curator、Playbook、Delta update、LLM client 的实际实现；
4. 画出一次任务从输入到 Playbook 更新的真实调用链；
5. 标注哪些模块可以复用，哪些位置适合接入 CAD；
6. 检查 Python 版本和依赖约束，评估 CadQuery/OCP 兼容性，但暂时不要安装依赖；
7. 给出 Phase 0 完成报告和 Phase 1 的详细实施计划。

所有路径、类名和函数名必须来自实际仓库，不要猜测。不要先重构，不要一次性修改多个模块。
```

---

## 13. 官方与技术资料

- ACE 官方仓库：<https://github.com/ace-agent/ace>
- 本项目 fork：<https://github.com/yinchangguwang/ace4cad>
- ACE 扩展指南：<https://github.com/ace-agent/ace/blob/main/EXTENDING_ACE.md>
- CadQuery 文档：<https://cadquery.readthedocs.io/>
- CadQuery GitHub：<https://github.com/CadQuery/cadquery>
- OCP Python bindings：<https://github.com/CadQuery/OCP>
- Open CASCADE Technology：<https://dev.opencascade.org/>
- FreeCAD：<https://www.freecad.org/>
- build123d 文档：<https://build123d.readthedocs.io/>

**版本原则**：先确认 fork 对应的官方 commit 和 `uv.lock`/依赖锁定情况，再选择与当前 Python、操作系统匹配的 CadQuery/OCP 版本。不要直接安装最新版而忽略 OCCT、Python ABI 和平台兼容性。

---

## 14. 本地实测记录与文档索引（2026-12-10）

### 14.1 环境事实

- 工作区 `D:\ace4cad`，`origin` = 自己的 fork，基线 commit `82709de`，开发分支 `feature/cad-mvp`。
- 统一使用 conda 环境 **`cad_agent`**（`C:\ProgramData\anaconda3\envs\cad_agent\python.exe`，Python 3.11.18）：`cadquery 2.8.0`、`cadquery-ocp 7.9.3.1.1`、`openai`、`tiktoken`、`python-dotenv`、`pytest` 均已安装，`import ace` 可用。
- 不需要为 CAD 另建环境，也不需要把 CAD 依赖写进 `pyproject.toml`。
- **LLM 服务已选定并实测打通**：用 `openai` 包访问 DeepSeek 的 OpenAI 兼容端点（`api_provider="deepseek"`，`DEEPSEEK_API_KEY`，可选 `DEEPSEEK_BASE_URL`）。`utils.initialize_clients` 已增加该分支，`.env.example` 已补模板。
  - 账号可用模型：**`deepseek-flash`（DeepSeek-V4.1-Flash）**、`deepseek-v4-pro`。
  - 旧名 `deepseek-chat` / `deepseek-reasoner` 是 V3.x 时代的别名，**已下线**，不能再用于论文实验。
  - 这两个模型**默认开启思考模式**，可用 `extra_body={"thinking": {"type": "enabled/disabled"}}` 或 `reasoning_effort: low/high/max` 控制；`llm.timed_llm_call` 目前不透传 `extra_body`，Phase 3 需补一个可选参数并写入 `run_config.json`，否则实验无法声明思考设置。
- **当前唯一阻塞项**：~~尚未提供 `DEEPSEEK_API_KEY`~~ 已解决（2026-12-10 填入并实测）。现在 Phase 3+ 的 LLM 环节可以执行；Phase 0 的「官方示例跑通」待跑（`eval/finance/run.py` 的 `--api_provider` 选项里还没有 `deepseek`，属于一行改动）。
- **进度**：Phase 0–6 已完成（`pytest tests/cad` → 197 passed；数据集 30 条；闭环 demo 跑通；B0–B4 开关就绪）；下一步 Phase 7（对照实验与消融，方案见 `docs/PHASE7_PLAN.md`）。详见 `docs/PROGRESS.md`。
- **已知瓶颈**：两条测试任务在空 playbook 下已 100%，测试集饱和 → Phase 7 先做 B0 摸底，再补充更难任务。
- **实验用模型配置固定**：`configs/llm/deepseek_flash_high.json` → 三角色统一 `deepseek-flash`、`thinking=enabled`、`reasoning_effort=high`、`temperature=0.0`、`max_tokens=8192`。四个关键值必须同时出现在 `run_config.json` 里，否则实验不可复现。

### 14.2 必须记住的集成约束

| # | 约束 | 依据 |
|---|---|---|
| 1 | `answer_is_correct` 会在评测路径被调用两次以上（逐样本 + 准确率聚合），CAD 版必须缓存执行结果 | `utils.py:188`、`utils.py:273` |
| 2 | Generator 的 `final_answer` 只能是字符串；CAD 程序直接放这个字段 | `utils.py:100` `extract_answer` |
| 3 | 几何证据只能通过 `environment_feedback` 进入 Reflector，而它在 `ace/ace.py:515,560`、`ace/ace_batch.py:535,579` 被写死 | 需最小钩子 |
| 4 | Playbook 分节 slug 必须 ≥3 字母，否则 bullet id 抽取失败、helpful/harmful 失效 | `ace/core/generator.py:115`、`utils.py:52` |
| 5 | `evaluate_test_set` 默认 `test_workers=20`，CAD 需下调以避免并发子进程抢占 | `ace/ace.py:132`、`utils.py:202` |
| 6 | eval_only 模式没有反思与 Curator，只适用于「给定 playbook 评测」 | `ace/ace.py:331` |
| 7 | Curator 实际只应用 ADD 操作，UPDATE/MERGE/DELETE 未实现 | `playbook_utils.py:96` |
| 8 | STEP 导出失败不抛异常；空 Workplane `.val()` 是 `Vector`；`TopExp_Explorer` 计边翻倍 | 本机实测，见 `docs/BASELINE.md` §3.1 |
| 9 | 官方 `utils.evaluate_test_set` 用 emoji 打印，中文 Windows（GBK）控制台会 `UnicodeEncodeError` | 入口 `eval/cad/run.py` 启动时重配 stdout/stderr 为 UTF-8 |
| 10 | `execute_program` 的 workdir 若是相对路径，子进程会以自身 cwd 再解析一次 | 已在 executor 内 `resolve()` |
| 11 | 任务 `metadata` 会整体进入 prompt（`to_sample` 的 context） | oracle 信息必须放在 `_` 前缀的私有 metadata 中 |
| 12 | 纯文本反思会把训练任务的具体常数写进 Playbook（实测：24000、25132.741229） | Phase 4/6 用「任务特异常数比例」量化；Phase 5 用 applicability 约束 |
| 13 | Windows 下用 PowerShell 写出的 JSON 可能带 UTF-8 BOM，`json.loads` 会直接失败 | 任务/配置/报告的读取统一用 `utf-8-sig` |
| 14 | 几何证据只能通过 `environment_feedback` 进入 Reflector；该字符串被 4 处写死 | 已由 `utils.build_environment_feedback` 钩子接管，官方措辞逐字回退 |
| 15 | `apply_curator_operations` 按**分节**追加 bullet，新 bullet 的文本顺序 ≠ Curator operations 顺序 | 新条目与 operation 的配对必须按 content 匹配，不能按索引 `zip` |
| 16 | 短文本的 token-Jaccard 对一词之差很敏感（6 token 时约 0.71） | 去重阈值 0.85 只适合较长规则；短条目退化为「归一化后完全相等」 |

### 14.3 文档索引

| 文档 | 用途 |
|---|---|
| `docs/ACE4CAD_CAD领域适配科研计划书.md` | 总路线图（本文件） |
| `docs/ACE_CODEBASE_MAP.md` | 真实调用链、数据契约、CAD 接入点与最小核心改动 |
| `docs/BASELINE.md` | Git / Python / 依赖版本、CadQuery-OCP 实测结果与踩坑 |
| `docs/PHASE1_PLAN.md` | Phase 1 的文件级实施细节（接口、报告 schema、测试用例、命令） |
| `docs/PHASE3_PLAN.md` | Phase 3（接入 Generator）的文件级实施方案 |
| `docs/PHASE4_PLAN.md` | Phase 4（几何证据驱动 Reflector）的文件级实施方案 |
| `docs/PHASE5_PLAN.md` | Phase 5（CAD Playbook 与 Curator）的文件级实施方案 |
| `docs/PHASE6_PLAN.md` | Phase 6（端到端闭环 + 对照基线骨架）的文件级实施方案 |
| `docs/PHASE7_PLAN.md` | Phase 7（对照实验与消融）的实验矩阵与控制变量 |
| `docs/DATASET_STRATEGY.md` | 数据集来源与开源数据集调研（UniCAD/Text2CAD/Fusion360/MFCAD++/DeepCAD）、任务形态与经验迁移边界 |
| `docs/PROGRESS.md` | 每阶段进度、关键发现、待确认事项 |
| `configs/llm/deepseek_flash_high.json` | 三角色 LLM 配置（模型/温度/思考模式/max_tokens） |
| `examples/cad/` | 4 个示例任务 + 4 个参考程序 + 无 LLM 端到端演示 |
| `eval/cad/` | ACE 适配层：入口、DataProcessor、CAD Generator prompt、种子数据集 |
| `scripts/build_seed_tasks.py` | 用参考程序在内核里生成 GT 并写出数据集 |
