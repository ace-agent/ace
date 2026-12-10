# Phase 1 实施方案：独立 CAD 几何验证原型

> 目标：**不接 ACE**，先证明「CadQuery/OCP 能稳定执行几何检查，并输出确定性、可复现、可机器校验的 JSON 证据报告」。
> 依据：科研计划书 §2.4（验证分层 Level 0–2）、§7 Phase 1、§12 协作协议。
> 环境：conda `cad_agent`（Python 3.11.18 / cadquery 2.8.0 / cadquery-ocp 7.9.3.1.1），见 `docs/BASELINE.md`。

---

## 1. 本阶段要解决的问题

Phase 0 已确认 ACE 的 `answer_is_correct(predicted, ground_truth)` 是**纯字符串比较**，几何事实必须由确定性代码产生。因此 Phase 1 的唯一职责是：

> 给定一个已构建的 CadQuery 形状（或 STEP 文件），输出一份**只包含内核实测值**的 JSON 报告，并能按任务约束判定 pass/fail。

本阶段**不做**：LLM 调用、程序生成、子进程执行、ACE 集成、与 Ground Truth 的形似度比较（Level 4）。

## 2. 一处需要说明的结构调整（已在计划书 §4 记录）

科研计划书 §4 建议 CAD 模块放在 `ace/cad/`。实际实施改为**两个包**：

```
cadkit/           # 纯几何核心：不 import 任何 LLM/ACE 代码
eval/cad/         # ACE 适配层（Phase 2+ 才建）：data_processor.py、run.py、prompts
```

理由：

1. **依赖方向干净**：`eval/cad` → `cadkit`，`cadkit` 不反向依赖 ACE，避免 `import ace` 连带 `openai` 进入被沙箱执行的 CAD 子进程（Phase 2 的子进程只需几何内核）。
2. **可独立测试**：`python -m pytest tests/cad` 不需要 API key。
3. ACE 核心文件零改动，符合计划书 §3.2 修改原则。

`ace/cad/` 这个名字不再使用；如果将来需要放「与 ACE 强耦合的 CAD 逻辑」，再放 `eval/cad/`。

## 3. 目录与文件（本阶段全部新增）

```
cadkit/
  __init__.py               # 导出公共 API + 版本号
  geometry_inspector.py     # Level 1–2：有效性、实体数、包围盒、体积/面积/质心、拓扑统计
  step_io.py                # STEP 导出/导入 + round-trip 一致性检查
  validator.py              # 把报告与任务约束比对，输出 pass/fail 明细
  evidence.py               # 报告 schema 常量、序列化、浮点归一化、读写
tests/
  cad/
    conftest.py             # 固定临时目录到工作区内（沙箱限制，见 BASELINE §3.1）
    test_geometry_inspector.py
    test_step_io.py
    test_validator.py
```

## 4. 模块接口（先定接口，再写实现）

### 4.1 `cadkit/geometry_inspector.py`

```python
def inspect_shape(shape, *, units: str = "mm") -> dict
def inspect_workplane(wp, *, units: str = "mm") -> dict
def kernels() -> dict          # {"cadquery": "2.8.0", "ocp": "7.9.3.1"}
```

- 输入为 `cadquery.Workplane` 或 CadQuery `Shape`/OCP `TopoDS_Shape`。
- **空形状判定**：`len(wp.objects) == 0` / `len(wp.vals()) == 0` / `shape is None`，**禁止**用 `wp.val() is None`（`val()` 返回 `Vector`）。
- **拓扑计数**：`TopExp.MapShapes_s(shape, TopAbs_*, TopTools_IndexedMapOfShape)` 取 `Extent()`，**禁止**用 `TopExp_Explorer` 计边（会翻倍）。
- **有效性**：`BRepCheck_Analyzer(shape).IsValid()`；同时记录 `ShapeType()`（`Solid`/`Compound`/`Shell`…）。
- 非形状输入抛 `TypeError`/`ValueError`，不使用静默兜底。

### 4.2 `cadkit/step_io.py`

```python
def export_step(shape_or_wp, path) -> dict     # {"success","path","size_bytes","exists","error"}
def import_step(path)
def roundtrip_check(shape_or_wp, path, *, volume_rel_tol=1e-6) -> dict
```

- **必须显式校验文件存在与大小**：`cq.exporters.export()` 失败时不抛异常（实测坑，见 BASELINE §3.1），不能只看有没有异常。
- `roundtrip_check` 返回导出前后 `solid_count`、`volume`、`bbox` 的对比与 `passed`。

### 4.3 `cadkit/validator.py`

```python
def validate(report: dict, spec: dict) -> dict
```

`spec`（任务侧声明的期望，全部可选）：

```json
{
  "expected_solid_count": 1,
  "require_valid_shape": true,
  "require_non_null": true,
  "bbox_size": {"x": 60.0, "y": 40.0, "z": 10.0, "tolerance": 0.01},
  "volume": {"target": 23717.256661, "rel_tolerance": 0.001}
}
```

输出：

```json
{
  "passed": false,
  "checks": [
    {"name": "shape_not_null", "passed": true,  "expected": true, "actual": false, "tolerance": null},
    {"name": "expected_solid_count", "passed": false, "expected": 1, "actual": 2, "tolerance": 0}
  ],
  "failed_checks": ["expected_solid_count"]
}
```

- **只做确定性比较**；不做「大致像不像」的模糊判断。
- Level 3（孔位、相对边距）留到 Phase 3/4，但 `checks` 结构已按可扩展设计（每条 check 带 `name/expected/actual/tolerance`）。

### 4.4 `cadkit/evidence.py`

```python
SCHEMA_VERSION = "0.1.0"
def make_report(*, task_id, execution, shape_report, constraint_report) -> dict
def to_json(report, *, indent=2) -> str
def round_floats(obj, ndigits=6)          # 报告数值归一化，保证可复现
def save_report(report, path) -> None
```

报告顶层（Phase 1 字段，Phase 2 起只增不改）：

```json
{
  "schema_version": "0.1.0",
  "task_id": null,
  "generated_at": "…",
  "units": "mm",
  "kernel": {"cadquery": "2.8.0", "ocp": "7.9.3.1"},
  "execution": {"status": "not_run"},
  "shape": {
    "is_null": false, "is_valid": true, "shape_type": "Solid",
    "solid_count": 1, "shell_count": 1,
    "volume": 24000.0, "area": 5200.0,
    "centroid": [0.0, 0.0, 0.0],
    "bbox": {"x": [-30.0, 30.0], "y": [-20.0, 20.0], "z": [-5.0, 5.0]},
    "bbox_size": [60.0, 40.0, 10.0]
  },
  "topology": {
    "faces": 6, "edges": 12, "vertices": 8,
    "faces_by_surface_type": {"GeomAbs_Plane": 6},
    "edges_by_curve_type": {"GeomAbs_Line": 12},
    "cylinders": []
  },
  "constraints": {"passed": true, "checks": [], "failed_checks": []}
}
```

> 上表中的数值是**格式示意**，真实值由 Phase 1 代码算出来后再固化进测试断言；不允许手写进文档当结果。

## 5. 测试用例（`tests/cad/`）

| # | 用例 | 关键断言 |
|---|---|---|
| 1 | `box(60,40,10)` | `is_null=False`、`is_valid=True`、`shape_type="Solid"`、`solid_count=1`、`faces=6`、`edges=12`、`vertices=8`、`volume≈24000`、`bbox_size=[60,40,10]` |
| 2 | `box.fillet(3)` | `valid=True`、`shape_type="Compound"`、`solid_count=1`、`volume < 24000` 且 `volume` 与首次运行完全一致（确定性） |
| 3 | `box + hole(6)` | 面类型直方图含 `GeomAbs_Cylinder`；`cylinders` 出现 `radius≈3.0`；`volume ≈ 24000 - π·3²·10`（容差 1e-6） |
| 4 | 两个不相交 box 的 union | `solid_count=2`；`validate(..., {"expected_solid_count": 1})` 判 fail 且 `failed_checks=["expected_solid_count"]` |
| 5 | 空 `Workplane("XY")` | `is_null=True`，不抛异常；`validator` 的 `require_non_null` 判 fail |
| 6 | 圆角半径过大 `fillet(50)` | 抛异常（`StdFail_NotDone`）；测试断言「失败以异常形式暴露」，供 Phase 2 Executor 捕获分类 |
| 7 | STEP round-trip（box / fillet / hole 三种） | 体积相对误差 < 1e-6、`solid_count` 与 bbox 一致、`passed=True` |
| 8 | 导出到不可写目录 | `export_step` 返回 `success=False`（而不是静默成功） |
| 9 | 同一形状连续 inspect 两次 | 报告深比较完全相等（确定性） |
| 10 | `inspect_shape(None)` | 抛 `TypeError`/`ValueError`，不返回伪报告 |

## 6. 运行命令（Windows PowerShell）

```powershell
cd D:\ace4cad
$py = "C:\ProgramData\anaconda3\envs\cad_agent\python.exe"

# 单个模块冒烟
& $py -c "from cadkit.geometry_inspector import inspect_workplane; import cadquery as cq; import json; print(json.dumps(inspect_workplane(cq.Workplane('XY').box(60,40,10)), ensure_ascii=False, indent=2))"

# 全量测试
& $py -m pytest tests/cad -v

# 只跑确定性/round-trip 相关
& $py -m pytest tests/cad -v -k "deterministic or roundtrip"
```

## 7. 验收标准

1. `pytest tests/cad` 全绿，且**不需要任何 API key**。
2. 同一输入重复运行，报告逐字节稳定（浮点已归一化）。
3. 所有几何数值都来自内核（`BRepGProp`/`Bnd_Box`/`BRepCheck`/`TopExp`），代码中**不出现手写的期望几何值作为输出**。
4. 空形状、多实体、圆角失败、STEP 导出失败四类异常路径都有测试覆盖。
5. ACE 核心文件零改动（`git diff --stat` 只包含新增文件）。
6. 不修改 `pyproject.toml`；不新增第三方依赖。

## 8. 常见错误与排查

| 现象 | 原因 | 处理 |
|---|---|---|
| `export-no-file` / 报告里 `success=False` | 目标目录不可写（沙箱），CadQuery 不抛异常 | 把运行目录放在工作区内；检查 `exists`/`size_bytes` |
| `edges` 数是真实值的 2 倍 | 用 `TopExp_Explorer` 计数 | 改 `TopExp.MapShapes_s` + `TopTools_IndexedMapOfShape` |
| `AttributeError: 'Vector' object has no attribute 'wrapped'` | 空 Workplane 的 `val()` 是 `Vector` | 先判 `len(wp.objects)==0` |
| `StdFail_NotDone` | 圆角/布尔参数在几何上不可行 | 属于预期失败，Phase 2 归类为 `kernel_operation_failed` |
| `ModuleNotFoundError: cadkit` | 未在仓库根目录运行 | `cd D:\ace4cad` 后执行 |

## 9. 下一步（Phase 2 预告）

Phase 2 建 `cadkit/executor.py`（子进程 + 独立工作目录 + 超时 + 文件白名单）与 `cadkit/task_schema.py`（`instruction/units/coordinate_system/constraints/tolerances/reference_model/output_format/metadata`），产出 `program.py`、`model.step`、`execution.json`、`geometry_report.json` 四件套。

---

## 10. 实施结果（2026-12-10 已完成）

```
python -m pytest tests/cad -q
33 passed in 1.48s
```

### 10.1 与计划的差异

| 项 | 计划 | 实际 |
|---|---|---|
| 测试用例数 | 10 个场景 | 33 个测试（同一场景拆成多条断言；参数化 STEP round-trip） |
| 公共 API | `inspect_shape` / `inspect_workplane` | 追加 `inspect(obj)`（按类型分派）与 `is_empty_workplane(wp)` |
| 圆角失败用例 | 断言失败被捕获 | 内核抛 `StdFail_NotDone`，测试断言异常类型/消息，交由 Phase 2 Executor 归类 |
| 「导出到不可写目录」用例 | 用系统临时子目录 | 改为「父路径是普通文件」，跨平台确定失败，避免依赖沙箱 ACL |
| 槽/凸台示例 | 计划中提及 | 本阶段未做（属任务集内容，Phase 2 数据里补齐）；内核层面 box/fillet/hole 已覆盖 |

### 10.2 报告实际字段（与 §4.4 一致，仅记录已验证的取值来源）

- `shape.is_valid` ← `BRepCheck_Analyzer(...).IsValid()`
- `shape.shape_type` ← `TopoDS_Shape.ShapeType()`（box=`Solid`，fillet/hole=`Compound`）
- `shape.volume/area/centroid` ← `BRepGProp.VolumeProperties_s` / `SurfaceProperties_s`
- `shape.bbox/bbox_size` ← `BRepBndLib.AddOptimal_s` + `Bnd_Box.Get()`
- `topology.*` ← `TopExp.MapShapes_s` + `TopTools_IndexedMapOfShape`
- `topology.faces_by_surface_type` / `edges_by_curve_type` ← `BRepAdaptor_Surface/Curve.GetType()`
- `topology.cylinders` ← `BRepAdaptor_Surface(...).Cylinder()`（半径/轴向/轴点）

### 10.3 运行方式

```powershell
cd D:\ace4cad
& C:\ProgramData\anaconda3\envs\cad_agent\python.exe -m pytest tests/cad -v
```

无需 API key，无需新增第三方依赖。
