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

## Phase 2 — CAD Task Schema 与 Executor ⏳ 下一步

要做：`cadkit/task_schema.py`（任务/约束/单位/坐标系）、`cadkit/executor.py`（子进程 + 独立工作目录 + 超时 + 路径白名单）、`cadkit/sandbox.py`、四个产物（`program.py` / `model.step` / `execution.json` / `geometry_report.json`）。

---

## 待确认事项

1. ~~**DeepSeek API key**~~：2026-12-10 已填入 `.env`，实测 `models.list()` 返回 `deepseek-flash`、`deepseek-v4-pro`；旧名 `deepseek-chat`/`deepseek-reasoner` 已不可用。
2. **实验用模型与思考模式**：默认 `deepseek-flash`（默认开启思考）。是否固定 `thinking=enabled, effort=high`（复现性强、成本高）还是分角色设置，需要定；`llm.py` 需增加 `extra_body` 透传才能控制。
3. **是否补配 `upstream`**：`git remote add upstream https://github.com/ace-agent/ace.git`（需要网络）。
