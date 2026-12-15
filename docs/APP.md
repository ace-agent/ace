# ACE4CAD Studio（Web 前端 / 应用）

一个本地运行的 Web 应用：输入一段自然语言描述 → 生成 CadQuery 程序 → 在沙箱中执行并做几何检查 →
给出渲染后的 3D 模型（可旋转/缩放/平移）与 CadQuery 代码；开启「在线更新 Playbook」时，每次生成
还会像 ACE 一样做一次反思与整理，把经验写回该应用的 Playbook。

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

> 建议在实验（`scripts/run_experiment.py`）跑批时不要大量使用本应用：每次在线更新会额外消耗
> 2 次 LLM 调用（Reflector + Curator），会挤占 API 额度、拖慢后台实验。

## 界面

- 左侧：输入框、示例提示、在线更新开关、模型档位（8k / 32k）、生成按钮、进度与结果徽标、历史记录
- 右侧：3D 预览（three.js，鼠标左键旋转 / 右键平移 / 滚轮缩放；含线框、自适应视图、重置视角），
  下方三个标签页：CadQuery 代码、几何检查、Playbook 更新
- 顶部：当前 Playbook 条目数

## 处理链路（一次请求 = 一个 ACE step）

```
instruction
  │  Generator（复用 CAD_GENERATOR_PROMPT）
  ▼
CadQuery 程序
  │  cadkit 沙箱子进程执行 + Level 0–3 几何检查
  ▼
几何报告 / STEP / STL
  │  build_reflection_brief → evidence_refs
  ▼
Reflector（CadReflector，证据引用校验）
  │  bullet tags（helpful/harmful）+ reflection
  ▼
Curator（CadCurator + PlaybookStore：去重 / 晋升 / 淘汰 / 剪枝 + sidecar/audit）
  ▼
app/state/playbook.txt（下一次生成就会用到）
```

没有 ground truth：应用使用无 GT 的 Reflector/Curator prompt，并把几何 brief（`verdict`、执行状态、
检查失败项、拓扑/包围盒/体积）作为证据。

## 与 ACE 的 offline / online adaptation 关系

是的，这正是 ACE 的 **offline adaptation → online adaptation** 结构：

- **offline adaptation（实验阶段）**：用一批任务运行 `run_experiment.py` / `eval.cad.run`，
  Reflector + Curator 反复更新 Playbook；当前应用首次启动时使用的就是实验产出的已适应 Playbook
  快照（`app/state/playbook.txt` 从最近一次 B4 适应结果复制；仓库里还提交了 `app/seed/` 快照，
  保证新检出也能直接使用）。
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

## 种子 Playbook

- 首次启动：`ensure_state()` 依次尝试
  `results/experiment_clean20/B4/.../final_playbook.txt` →
  `results/experiment_v3/B4/.../final_playbook.txt` → `results/smoke_p5/...` →
  仓库内 `app/seed/playbook.txt`；
- 当前提交的种子来自 **实验 v3 的 B4 r1 适应结果**（20 条经验）；clean20 实验完成后可用
  `& $py -m app.server --reseed` 换成干净版；
- 种子只初始化一次；之后的在线更新持续累积在 `app/state/`。

## 文件

| 文件 | 作用 |
|---|---|
| `app/server.py` | aiohttp 服务：`/`、`/api/generate`、`/api/jobs/{id}`、`/api/playbook`、`/api/history`、`/api/runs/{id}`、`/api/runs/{id}/{file}`、`/static` |
| `app/pipeline.py` | 生成→执行→判分→渲染→反思→整理 的完整链路；状态与 Playbook 读写；`parse_generation` 解析 `final_answer`；STL 导出 |
| `app/static/index.html`、`styles.css`、`app.js`、`viewer.js` | 前端（three.js + OrbitControls，本地 vendored，无 CDN 依赖） |
| `app/static/vendor/three.module.js`、`OrbitControls.js` | three.js r160 |
| `app/seed/` | 默认种子 Playbook 快照 |

## 已知限制

- 面向单用户本地演示：无鉴权、无多租户、任务串行（aiohttp 线程池）；
- 3D 预览用 STL 网格（由 STEP 在服务端转换），复杂零件转换需要几秒；
- 32k 档位在复杂提示上可能触发长推理（单次可超过 1 分钟），界面会一直显示进度阶段；
- 生成的程序受 `cadkit` AST 白名单约束（`import cadquery as cq` / `math`，不得读写文件）。
