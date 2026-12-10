# 基线环境与依赖（Phase 0 产物）

> 采集时间：2026-12-10；仓库 `D:\ace4cad`，分支 `feature/cad-mvp`，基线 commit `82709de`。

## 1. Git 状态

| 项 | 值 |
|---|---|
| `origin` | `git@github.com:yinchangguwang/ace4cad.git`（fork，SSH 协议） |
| `upstream` | **未配置**（计划书 §3.3 建议添加官方上游，见 §7） |
| 当前分支 | `main`（Phase 0 检查时）→ 已新建 `feature/cad-mvp` |
| HEAD | `82709de` `feat: parallelize ACE ComBEE proposals with LLM reducer (#39)` |
| 工作区 | 干净，仅 `docs/` 未跟踪 |
| 模型配置 | **无 `.env` 文件**，仅有 `.env.example` 模板 |

## 2. Python 环境（conda `cad_agent`）

| 项 | 值 |
|---|---|
| 解释器 | `C:\ProgramData\anaconda3\envs\cad_agent\python.exe` |
| Python | 3.11.18 (Anaconda, MSC v.1942 64bit) |
| 仓库 `.python-version` | 3.12（仅记录，未使用；`pyproject.toml` 要求 `>=3.10`，3.11 满足） |
| `uv` | 已安装：`C:\Users\admin\.local\bin\uv.exe`（本阶段不使用，避免影响 conda 环境） |

已安装的**关键**包（`python -m pip list` 实测）：

| 包 | 版本 | 用途 |
|---|---|---|
| `cadquery` | 2.8.0 | 主建模 API（LLM 生成程序的执行接口） |
| `cadquery-ocp` | 7.9.3.1.1 | OCCT Python 绑定（几何/拓扑检查） |
| `cadquery-ocp-proxy` | 7.9.3.1.1 | OCP 加载代理 |
| `numpy` | 2.4.6 | 数值处理 |
| `openai` | 3.46.0 | ACE 的 LLM 客户端 |
| `tiktoken` | 0.14.0 | `utils.count_tokens` |
| `python-dotenv` | 1.2.4 | `.env` 加载 |
| `pytest` | 9.2.0 | Phase 1 自动化测试 |
| `langchain-openai` | 1.7.4 | 与本项目无直接关系，无需使用 |
| `pydantic` | 已安装 | 可选：证据报告 schema 校验 |

**缺失（均为可选或后续需要）**：

| 包 | 何时需要 | 处理建议 |
|---|---|---|
| `sentence-transformers`、`faiss-cpu`、`scikit-learn` | 仅 `--use_bulletpoint_analyzer` 去重功能需要 | Phase 1/2 不装；若后续要启用再装，并锁定版本 |
| `together`、`sambanova` | 仅当选用这两家 provider 时需要 SDK | 填了 API key 后再决定 |
| `jsonschema` | 若要严格校验证据报告 schema | 可选，可先用 `pydantic` 或纯 dict 校验 |

已验证：在 `cad_agent` 环境下 `import ace` 成功（仅打印一条 sentence-transformers/faiss 缺失的警告，不影响运行）。

## 3. CadQuery / OCP 实测结果

在 `cad_agent` 环境中实测通过（不是文档推断）：

| 检查项 | 结果 |
|---|---|
| `import cadquery`, `cq.__version__` | `2.8.0` |
| `import OCP`, `OCP.__version__` | `7.9.3.1` |
| `BRepCheck_Analyzer(shape).IsValid()` | 可用，box/fillet/hole 均 `True` |
| `BRepGProp.VolumeProperties_s` / `SurfaceProperties_s` | 可用，体积/面积/质心正确 |
| `Bnd_Box` + `BRepBndLib.Add_s` | 可用，包围盒正确 |
| `BRepAdaptor_Surface` / `BRepAdaptor_Curve` | 可用，可区分 `GeomAbs_Plane`/`GeomAbs_Cylinder`、`GeomAbs_Line`/`GeomAbs_Circle` |
| 圆柱面半径/轴向（孔识别） | 可用：`BRepAdaptor_Surface(...).Cylinder().Radius()/.Axis()` |
| STEP 导出 + 重新导入 | 可用，体积相对误差 ~1e-16，实体数/包围盒一致 |
| 圆角失败（半径过大） | 抛 `StdFail_NotDone: BRep_API: command not done`，**不会返回 None** |

### 3.1 实测踩到的四个坑（直接影响 Validator 设计）

1. **STEP 导出可能静默失败**：`cq.exporters.export()` 在无法创建目标文件时**不抛异常也不产出文件**。因此 Level 0 检查必须显式校验「文件存在 + 大小 > 0 + 能重新导入」，不能只看有没有异常。
   （本机触发原因：DSH 沙箱只允许写入工作区 `D:\ace4cad` 与临时目录根部，`tempfile.mkdtemp()` 新建的子目录不可写。项目运行目录因此必须放在工作区内。）
2. **空 Workplane 的 `val()` 不是 None**：`cq.Workplane("XY").val()` 返回 `Vector(0,0,0)`。判断「有没有建出东西」必须用 `len(wp.objects) == 0` 或 `len(wp.vals()) == 0`，不能用 `val() is None`。
3. **`val()` 的拓扑类型会变**：普通 `box()` 的 `val()` 是 `Solid`；`.fillet()`、`.faces().workplane().hole()` 之后变成 `Compound`（内含 1 个 Solid）。检查器必须走 `solids()`/`TopExp` 而非假设 `val()` 是 Solid。
4. **朴素遍历会重复计数边**：`TopExp_Explorer(shape, TopAbs_EDGE)` 对 box 得到 24 条（每条边被两个面各遍历一次），真实边数是 12。正确做法：`TopExp.MapShapes_s(shape, TopAbs_EDGE, TopTools_IndexedMapOfShape)` 取 `Extent()`，与 `wp.edges().size()` 一致（box=12、box+fillet=24、box+hole=15）。

## 4. 阻塞项

| 阻塞项 | 影响 | 严重度 |
|---|---|---|
| ~~无 `.env` / 无 key~~ | 2026-12-10：用户已在 `.env` 填入 `DEEPSEEK_API_KEY`，实测可列出模型并完成对话 | 已解决 |
| ~~provider 与模型未定~~ | 已定：`openai` 包 + DeepSeek 兼容端点（`api_provider="deepseek"`），模型 `deepseek-flash`（DeepSeek-V4.1-Flash） | 已解决 |
| 未配置 `upstream` | 无法同步官方更新 | 低 |
| conda CLI 在 DSH 沙箱下报 `PermissionError`（named pipe） | `conda env list`/`conda create` 会失败 | 低：直接用 `C:\ProgramData\anaconda3\envs\cad_agent\python.exe` 调用即可，无需 conda CLI |
| `.pytest_cache` 首次创建可能被沙箱拒绝（`WinError 5`） | pytest 只打印 warning，不影响测试结果 | 低：目录存在后即可正常写入；必要时 `-p no:cacheprovider` |

## 4.1 DeepSeek 端点实测（2026-12-10）

端点 `https://api.deepseek.com/v1`，通过 `openai` 包访问。

| 检查项 | 实测结果 |
|---|---|
| `.env` 自动加载 | ✅ `import utils` 即自动加载（`load_dotenv()` 在导入时执行）；**注意** `python -c`/stdin 方式调用 `load_dotenv()` 会因帧内省失败，需显式传路径 |
| `client.models.list()` | ✅ 仅返回两个模型：`deepseek-flash`、`deepseek-v4-pro` |
| 旧模型名 `deepseek-chat` / `deepseek-reasoner` | ❌ **不在列表中**（官方已将其标记为废弃/下线；新闻稿说明 V4-Flash 等旧模型已退役） |
| JSON mode（`response_format={"type":"json_object"}`） | ✅ 可用，返回可 `json.loads` 的对象 |
| `temperature=0.0` | ✅ 接受 |
| **思考模式** | `deepseek-flash` / `deepseek-v4-pro` **默认开启思考**；可用 `extra_body={"thinking": {"type": "enabled/disabled/adaptive"}}` 或 `reasoning_effort: low/high/max` 控制 |
| 思考对计费/延迟的影响 | 关思考：6 completion tokens；默认思考：19–51 tokens。同样一条 CAD Generator 风格的 prompt（179 prompt tokens）：`deepseek-flash` 3.32s / 413 completion tokens（含思考），`deepseek-v4-pro` 9.03s / 771 tokens |
| `max_tokens` 上限 | 设 200000 未报错（无需担心 4096 上限） |
| 返回体 | 除 `content` 外还带 `reasoning_content`（思考链），`usage.completion_tokens` 含思考 token |

**对项目的直接影响**：`llm.timed_llm_call` 目前无法传 `extra_body`。要做「思考开/关、effort 档位」的实验控制，需要在 `llm.py` 增加一个可选参数，并由 ACE 配置透传、写入 `run_config.json` 以保证可复现。这是 Phase 3 的最小改动之一。

## 5. 复现命令（PowerShell）

```powershell
# 1. 环境自检
& C:\ProgramData\anaconda3\envs\cad_agent\python.exe -c "import cadquery, OCP, sys; print(sys.version); print(cadquery.__version__, OCP.__version__)"

# 2. ACE 基线可导入性
cd D:\ace4cad
& C:\ProgramData\anaconda3\envs\cad_agent\python.exe -c "import ace; print(ace.__version__)"

# 3. LLM 连通性（.env 已配置时）
& C:\ProgramData\anaconda3\envs\cad_agent\python.exe -c "from utils import initialize_clients; c,_,_=initialize_clients('deepseek'); print([m.id for m in c.models.list().data])"

# 4. CAD 几何测试
& C:\ProgramData\anaconda3\envs\cad_agent\python.exe -m pytest tests/cad -q
```

## 6. 结论

- **CadQuery + OCP 在 `cad_agent` 环境可用且版本自洽**（2.8.0 / 7.9.3.1.1，Python 3.11），科研计划书 §2.1 的技术选型可以落地。
- **ACE 核心可在同一环境运行**，无需为 CAD 另建环境；CAD 依赖不需要写进 `pyproject.toml`（避免污染官方依赖），按「按需安装、记录版本」处理。
- Phase 1（独立几何验证原型）已完成：`cadkit/` + `tests/cad/`，33 个测试全绿，不依赖任何 LLM key。
- Phase 2（Task Schema + Executor）已完成：子进程执行 + AST 白名单 + 超时 + 父进程评分；`pytest tests/cad` → 91 passed（27 s），`examples/cad/demo_executor.py` 4/4 通过。
- **子进程执行实测**：单次 CAD 执行约 **1.8 s**（主要是 `import cadquery`）；子进程环境必须含 `USERPROFILE`（否则 OCCT 展开 `~` 报 `Could not determine home directory`）；`subprocess.run(timeout=…)` 能在 2.0 s 内杀掉死循环。
- LLM 服务已打通：`openai` 包 + DeepSeek 兼容端点，`utils.initialize_clients` 支持 `deepseek`，`.env` 中的 key 可自动加载；可用模型为 `deepseek-flash`（V4.1-Flash）与 `deepseek-v4-pro`，旧的 `deepseek-chat`/`deepseek-reasoner` 已下线。
- 实验模型配置固定在 `configs/llm/deepseek_flash_high.json`（`deepseek-flash` + `thinking=enabled` + `reasoning_effort=high` + `temperature=0`）；`llm.py` 需在 Phase 3 补 `extra_body` 透传。

## 7. 待办（低成本）

```powershell
git remote add upstream https://github.com/ace-agent/ace.git
git fetch upstream
```
（需要网络与 GitHub 访问权限；若失败不影响 Phase 1。）
