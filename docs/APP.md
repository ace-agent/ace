# ACE4CAD Studio（Web 前端 / 应用）

一个本地运行的 Web 应用：输入一段自然语言描述 → 生成 CadQuery 程序 → 在沙箱中执行并做几何检查 →
给出渲染后的 3D 模型（可旋转/缩放/平移）与 CadQuery 代码；开启「在线更新 Playbook」时，每次尝试
都会像 ACE 一样做一次反思与整理，把经验写回该应用的 Playbook；未通过检查会自动重试（可设置尝试上限）。

## 启动

```powershell
cd D:\ace4cad
$py = "C:\ProgramData\anaconda3\envs\cad_agent\python.exe"
& $py -m app.server --port 8000
```

打开 <http://127.0.0.1:8000/>。

- `--state-dir app\state`：应用状态目录（默认）
- `--reseed`：用最新的已适应 Playbook 快照覆盖应用 Playbook
- 需要 `.env` 里的 `DEEPSEEK_API_KEY`（沿用实验配置）

> 建议在实验（`scripts/run_experiment.py`）跑批时不要大量使用本应用：在线更新开启时，**每次尝试**
> 额外消耗 2 次 LLM 调用（Reflector + Curator）；若设置「尝试上限 = 3」且前两次均失败，一次请求
> 最多会有 3 次生成 + 3 次反思 + 3 次整理，会挤占 API 额度、拖慢后台实验。

## 界面

- 左侧：输入框、示例提示、在线更新开关、模型档位（8k / 32k）、**尝试上限（1–5 次，默认 3）**、生成按钮、进度与结果徽标、历史记录
- 右侧：3D 预览（three.js，鼠标左键旋转 / 右键平移 / 滚轮缩放；含线框、自适应视图、重置视角），
  下方三个标签页：CadQuery 代码、几何检查、Playbook 更新
- 顶部：**「实验案例」按钮**（打开 `/experiments`，见下节）、Playbook 条目数、刷新

## 处理链路（一次请求 = 一个 ACE step）

```
attempt = 1 .. max_attempts
┌──────────────────────────────────────────────────────┐
│ instruction (+ 上一次的 reflection)                   │
│   │  Generator（复用 CAD_GENERATOR_PROMPT）            │
│   ▼                                                  │
│ CadQuery 程序                                        │
│   │  cadkit 沙箱子进程执行 + Level 0–3 几何检查        │
│   ▼                                                  │
│ 几何报告 / STEP / STL                                │
│   │  build_reflection_brief → evidence_refs          │
│   ▼                                                  │
│ Reflector（CadReflector，证据引用校验）                │
│   │  bullet tags（helpful/harmful）+ reflection      │
│   ▼                                                  │
│ Curator（CadCurator + PlaybookStore：去重/晋升/淘汰/剪枝）│
│   ▼                                                  │
│ app/state/playbook.txt（下一次尝试就会用到）            │
└──────────────────────────────────────────────────────┘
  通过 → 结束（成功）；失败且未达上限 → 用新 Playbook + reflection 再次尝试；
  达到上限仍未通过 → 记为失败（历史记录里保留每次尝试的状态）
```

没有 ground truth：应用使用无 GT 的 Reflector/Curator prompt，并把几何 brief（`verdict`、执行状态、
检查失败项、拓扑/包围盒/体积）作为证据。

### 失败重试

- 「尝试上限」可选 1–5（默认 3）。某次尝试未通过（执行失败或几何检查不满足）时，若在线更新开启：
  先 Reflector 基于本次几何证据反思 → Curator 更新 Playbook → 下一次 Generator 同时拿到
  **reflection 文本和更新后的 Playbook** 再生成；达到上限仍未通过才记为失败；
- 若关闭在线更新：不做反思/整理，但把上一次失败的状态/异常/检查失败项作为简短反馈放入
  Generator 的 Reflection 槽位，再试（上限同样生效）；
- 历史记录里会保存 `attempts`（每次尝试的状态/是否通过/失败项/工作目录）与 `attempts_used` /
  `max_attempts`；界面徽标显示「尝试 2/3 次」，几何检查页顶部列出每次尝试的结果。

## 与 ACE 的 offline / online adaptation 关系

是的，这正是 ACE 的 **offline adaptation → online adaptation** 结构：

- **offline adaptation（实验阶段）**：用一批任务运行 `run_experiment.py` / `eval.cad.run`，
  Reflector + Curator 反复更新 Playbook；当前应用首次启动时使用的就是实验产出的已适应 Playbook
  快照（`app/state/playbook.txt` 在本地已替换为 `results/futurecad_b4/B4/r1/adapt/.../final_playbook.txt`；
  仓库里还提交了同一份 `app/seed/` 快照，77 条，保证新检出也能直接使用）。
- **online adaptation（使用阶段）**：每个用户请求都是一次「单样本 ACE 步骤」——生成、执行、
  反思、整理，并持久化到应用自己的 Playbook。

区别：实验中的适应是在固定任务集上批量做、受控可复现；应用中的在线适应面对的是开放的用户请求，
样本分布不受控，因此应用 Playbook 会「漂移」，不应用于论文中的对照结果。

## 隔离：不会影响实验

| 位置 | 谁写 | 谁读 |
|---|---|---|
| `results/experiment_*`、`results/ablations_*` 等 | 只有实验脚本 | 实验脚本、`build_results.py` |
| `app/state/`（Playbook、runs、历史） | 只有 Web 应用 | 只有 Web 应用 |
| `app/seed/` | 人工/脚本拷贝的种子快照 | 应用首次初始化 |

- 应用从不向 `results/` 写入；实验也从不读取 `app/state/`；
- 因此用户使用导致的 Playbook 变化**不会改变**任何已跑实验的结果，也不改变 `docs/RESULTS*.md`；
- 若之后想用应用里学到的新经验做实验，需要**显式**把 `app/state/playbook.txt` 作为
  `--initial_playbook_path` 传入，这是可审计的选择，不会自动发生。

## 产物与运行记录（应用）

所有状态都在 `app/state/`（被 .gitignore 忽略）：

```
app/state/
├── playbook.txt              # 当前应用 Playbook（下次生成使用）
├── playbook_meta.jsonl       # sidecar 元数据（applicability/evidence/status）
├── playbook_audit.jsonl      # 整理审计
├── runs_index.jsonl          # 每次（成功完成的）请求的完整记录（见下）
├── errors.jsonl              # 失败请求的记录（输入、错误信息、时间）
├── llm_logs/<run_id>/*.json  # 每次 LLM 调用的 prompt / response / token（Generator/Reflector/Curator）
└── runs/
    └── app-<run_id>/<hash>/  # 该次请求的几何工作目录
        ├── program.py        # 模型生成的 CadQuery 程序
        ├── model.step        # 导出的 STEP
        ├── model.stl         # 3D 预览网格
        ├── execution.json    # 执行状态、异常、往返检查
        ├── geometry_report.json  # 几何检查（含 expected(GT) vs actual）
        ├── task.json         # 该次任务定义（约束）
        └── runner_result.json
```

`runs_index.jsonl` 每行一条 JSON（由 `pipeline.generate_and_adapt` 追加），字段包括：

| 字段 | 内容 |
|---|---|
| `run_id` / `created_at` | 标识与时间 |
| `instruction` | 用户输入 |
| `program` / `reasoning` / `plan` | Generator 的输出 |
| `status` / `failure_type` / `is_correct` | 执行与检查结果 |
| `geometry` | 包围盒、体积、面积、面数/边数/圆柱数、实体数、有效性、往返检查 |
| `checks` | 每个约束检查项的 `passed / expected / actual` |
| `playbook` | 本次 Reflector/Curator 产生的操作、条目数、非参数化率、反思文本 |
| `prompt_tokens` / `completion_tokens` / `duration_s` | 成本与耗时 |
| `workdir` / `llm_log_dir` / `stl_url` / `step_url` / `code_url` | 产物位置 |

也就是说：**每次请求的输入与输出都被保存**（成功：`runs_index.jsonl` + `runs/` + `llm_logs/`；
失败：`errors.jsonl`）。历史记录界面读取的正是 `/api/history`（来自 `runs_index.jsonl`）。

## 查看实验案例与 ground truth 对比

实验产物在 `results/`（不在应用内）。每个测试/适应案例的目录：

```
results/<experiment>/<group>/r<k>/(eval|adapt)/
├── cad_execution_summary.json        # 每个任务的 status / constraints_passed / failed_checks / workdir
├── cad_runs/<task_id>/<hash>/
│   ├── program.py                    # 模型输出
│   ├── model.step
│   ├── geometry_report.json          # 检查项：name, passed, expected(GT), actual
│   ├── execution.json
│   └── task.json                     # 任务约束（GT）
└── ace_run_<timestamp>/
    ├── detailed_llm_logs/*.json      # 每一步 LLM 调用的 prompt / response
    ├── final_playbook.txt            # 适应结束的 Playbook
    ├── test_test_results.json        # 测试结果
    └── run_config.json               # 组与开关配置（审计）
```

一个方便的查看命令：

```powershell
$py = "C:\ProgramData\anaconda3\envs\cad_agent\python.exe"

# 列出某次评测所有任务与通过/失败
& $py scripts\show_task_result.py --summary results\clean_main\B4\r1\eval\cad_execution_summary.json

# 查看单个任务的完整对比：输入指令、模型程序、GT 约束、逐项 expected vs actual
& $py scripts\show_task_result.py `
    --summary results\clean_main\B4\r1\eval\cad_execution_summary.json `
    --task-id gen-hard_housing-0002 `
    --tasks data\curated\hard_test30.jsonl
```

## 实验案例页面（`/experiments`）

点击顶部「实验案例」按钮（或直接打开 `http://127.0.0.1:8000/experiments`），进入只读的实验案例浏览器：

- **左侧**：实验运行选择（`results/` 下所有 `experiment/group/rK/(adapt|eval)`，带案例数与通过数）、
  搜索与「全部/通过/未通过」过滤的案例列表；
- **右侧**：
  - 任务的自然语言描述、任务 id / 族 / 生成次数；
  - **模型执行结果 vs Ground Truth**：两个 3D 视图并排（均可旋转/缩放/平移），
    下方分别显示模型生成的 CadQuery 程序与 Ground Truth 参考程序（均可下载）；
  - 适应案例有多次生成（初始 / 反思后重生成 / 整理后生成），顶部「尝试」标签可切换查看每次的
    程序、模型与检查结果；
  - 「几何检查 / 失败原因」：通过/未通过提示、status / failure_type / 异常、逐项检查
    （expected(GT) vs actual）、几何摘要；
  - 「经验总结」：
    - **适应（adapt）**：从 `detailed_llm_logs` 读取该案例的 Reflector 输出
      （reasoning / observations / lessons / hypotheses）与 Curator 输出（ADD/UPDATE/DELETE 操作）；
    - **测试（eval_only）**：测试阶段不做反思，显示本次生成**引用的 Playbook 条目**及其内容
      （按 `run_config.json` 的 `initial_playbook_path` 解析；`clean_main`/`clean_ablations` 的
      路径会回退到 `experiment_clean20` 下的适应产物）；
  - 「Ground Truth 约束」：任务定义中的 GT 约束 JSON。

**Ground Truth 参考几何如何得到**：① 程序生成的测试/适应任务有 `metadata.family` 与 `metadata.generator_params`，
后端用 `scripts/generate_tasks.py` 的模板重建参考程序；② 导入的参考任务（例如 FutureCAD-50）把参考 CadQuery
程序保存在私有 `metadata._reference_program`，后端直接执行它。两种情况都在沙箱执行一次得到 GT 的 STEP 与
网格（首次需要几秒，之后缓存）。两者都没有的任务（例如早期 seed 或没有保存参考程序的外部导入数据）只显示 GT 约束。

**只读保证**：页面只读取 `results/` 与任务数据文件；网格与 GT 缓存写到 `app/state/cache/`
（`exp/`、`gt/`），不会修改任何实验结果。

API：`GET /api/experiments`、`/api/experiments/cases?run=…`、`/api/experiments/case?run=…&task_id=…`、
`/api/experiments/file?run=…&task_id=…&exec=N&name=…`、`/api/experiments/gt?task_id=…&name=…`。

## 种子 Playbook

- 首次启动：`ensure_state()` 从仓库内 `app/seed/playbook.txt` 初始化（**规范种子，优先**）；
  只有该文件缺失时才回退到 `results/experiment_clean20/B4/.../final_playbook.txt`；
- 提交的种子（`app/seed/playbook.txt` + `playbook_meta.jsonl` + `playbook_audit.jsonl`）是
  **FutureCAD-50 warm-start B4 r1 的 final_playbook 快照（77 条）**（2026-12-17 用
  `results/futurecad_b4/B4/r1/adapt/.../final_playbook.txt` 及其 meta/audit 替换；此前是 clean20 B4 r1 的 35 条）；
  GitHub 新 clone 没有 `results/`，因此开箱就用这份种子；
- 种子只初始化一次；之后的在线更新持续累积在 `app/state/`（gitignored）；可用
  `& $py -m app.server --reseed` 恢复 `app/seed` 这份规范种子。

## 文件

| 文件 | 作用 |
|---|---|
| `app/server.py` | aiohttp 服务：`/`、`/api/generate`、`/api/jobs/{id}`、`/api/playbook`、`/api/history`、`/api/runs/{id}`、`/api/runs/{id}/{file}`、`/static` |
| `app/pipeline.py` | 生成→执行→判分→渲染→反思→整理 的完整链路；状态与 Playbook 读写；`parse_generation` 解析 `final_answer`；STL 导出 |
| `app/static/index.html`、`styles.css`、`app.js`、`viewer.js` | 前端（three.js + OrbitControls，本地 vendored，无 CDN 依赖） |
| `app/static/vendor/three.module.js`、`OrbitControls.js` | three.js r160 |
| `app/seed/` | 默认种子 Playbook 快照 |

## 常见失败与排查（应用）

| 现象 | 原因 | 处理 |
|---|---|---|
| 生成很久后程序为空、徽标显示「未产出模型（no_result）」/「Generator 返回空内容」 | 默认档位 8k 的 `max_tokens` 被思考过程用尽（LLM 日志里 `response_num_tokens = 8192`、`response_length = 0`） | 切到「长任务（32k）」（现在默认就是 32k）；或简化描述 |
| 「约束不满足」且几何检查有 FAIL | 模型程序可运行但几何不对 | 打开「几何检查」看 expected vs actual；检查历史 Playbook 是否加入新的经验 |
| 执行状态 `step_roundtrip_mismatch` | 几何约束通过，但导出的 STEP 重新导入后 BRep 无效或误差超阈值 | 2026-12-16 起把往返体积相对容差从 1e-6 放宽到 1e-4（复杂圆角/扫掠形状实测有 ~1.2e-6 的误差）；BRep 无效仍算失败 |
| `runtime_error` / `syntax_error` | 程序里有 API 误用、拼写错误或被沙箱拒绝的 API | 查看「几何检查」页的异常信息 |
| Playbook 更新为 0 条 | Reflector/Curator 认为没有新经验，或条目与已有重复 | 正常现象 |

**档位选择**：「长任务（32k，推荐）」现在是界面默认；「快速（8k）」适合简单零件，但复杂/开放式描述（如带把手的马克杯）
容易把 8k 全花在思考上而返回空内容。切换档位后重新生成即可。

## 已知限制

- 面向单用户本地演示：无鉴权、无多租户、任务串行（aiohttp 线程池）；
- 3D 预览用 STL 网格（由 STEP 在服务端转换），复杂零件转换需要几秒；
- 32k 档位在复杂提示上可能触发长推理（单次可超过 1 分钟），界面会一直显示进度阶段；
- 生成的程序受 `cadkit` AST 白名单约束（`import cadquery as cq` / `math`，不得读写文件）。
