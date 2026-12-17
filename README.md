# ACE4CAD

> **Geometry-Grounded Reflection** — 把 [ACE](https://github.com/ace-agent/ace)（Agentic Context Engineering）的上下文演化方法引入 CAD 领域：用 OCCT 几何内核的**确定性证据**（而不是一句"对/错"）驱动 Reflector 反思，让 Generator → Reflector → Curator 三角色循环持续积累可复用的 CAD 经验（Playbook）。

<p>
<img alt="Python" src="https://img.shields.io/badge/Python-3.11-blue">
<img alt="CadQuery" src="https://img.shields.io/badge/CadQuery-2.8.0-9cf">
<img alt="License" src="https://img.shields.io/badge/License-Apache%202.0-green">
</p>

---

## 目录

- [这是什么](#这是什么)
- [与上游 ACE 的区别](#与上游-ace-的区别)
- [实验结果摘要](#实验结果摘要)
- [仓库结构](#仓库结构)
- [环境要求与安装](#环境要求与安装)
- [配置 API Key](#配置-api-key)
- [使用方式一：Web UI（前端）](#使用方式一web-ui前端)
- [使用方式二：命令行（后端 / 实验）](#使用方式二命令行后端--实验)
- [测试](#测试)
- [数据说明](#数据说明)
- [文档导航](#文档导航)
- [常见问题](#常见问题)
- [致谢与引用](#致谢与引用)

---

## 这是什么

输入一段自然语言任务，生成可执行的 **CadQuery** 程序，在沙箱中运行并导出 STEP；几何内核（OCCT）
实测体积 / 包围盒 / 表面积 / 孔（数量、直径、位置、通盲）/ 拓扑，再把这些**可引用的证据**送入
Reflector，由 Curator 把经验写入 CAD Playbook。

```
instruction → Generator(CadQuery) → 沙箱执行 → 几何检查(Level 0–3)
                  ↑                          │ 失败/成功 + 证据 brief
                  │                          ▼
          CAD Playbook ← Curator ← Reflector（带 evidence_ref 校验）
```

核心特性：

| 能力 | 说明 |
|---|---|
| **几何证据驱动的反思** | Reflector 只看到一份紧凑、忠实、可引用的几何 brief（`evidence_refs`）；引用了不存在证据的条目会被丢弃 |
| **刚性的几何判分** | Level 0–3：可执行 / STEP 往返有效 / 包围盒 / 体积 / 表面积 / 孔规格 / 通盲 / 壁厚 / 拓扑；对**构造方式无关**（同一实体用不同布尔方式构造不会误判） |
| **CAD Playbook** | 9 个 `CAD_*` 分节 + sidecar 元数据（applicability / evidence / status）+ 整理机制（参数化检测、去重、晋升、淘汰、剪枝、审计） |
| **难度校准** | 同一 token 预算下用 B0 跑 3 次，只保留通过率 1/3–2/3 的任务；撞 token 上限的任务会被剔除 |
| **可审计实验** | 所有组共用同一入口，组间差异只由 CLI 开关决定并写入 `run_config.json`；结果表由脚本从产物生成 |
| **Web 应用** | 输入自然语言 → 代码 + 3D 预览（旋转/缩放/平移）+ 几何检查 + Playbook 在线更新；支持 offline→online adaptation |
| **可复现数据** | 合成种子任务随仓库提交；其余任务可由 seed 程序化重建；外部数据有导入脚本（需接受原许可） |

---

## 与上游 ACE 的区别

保留 ACE 的三角色与 Playbook/Delta 机制，增加了 CAD 适配层：

| 位置 | 内容 |
|---|---|
| `cadkit/` | **新增**：确定性几何层（执行器 + AST 沙箱、Geometry Inspector、特征派生、验证器、证据 brief、STEP/STL I/O、任务 schema） |
| `eval/cad/` | **新增**：CAD prompt、数据处理器（执行缓存、两种判分模式）、`CadReflector`（证据校验）、`CadCurator`、`PlaybookStore`（sidecar + 整理）、NoOp 基线、指标 |
| `eval/cad/prompts/` | **新增**：CAD Generator / Reflector / Curator 提示词（含无 ground-truth 版本） |
| `scripts/` | **新增**：任务生成 / 导入 / 筛选（G2–G4b 质量门）、实验矩阵、结果表生成、闭环演示 |
| `app/` | **新增**：Web UI（aiohttp 后端 + three.js 前端，本地 vendored，不依赖 CDN） |
| `configs/` | **新增**：LLM profile（DeepSeek thinking 8k/32k）与 CAD Playbook 模板 |
| `tests/cad/` | **新增**：263 个 CAD 测试 |
| `ace/`、`llm.py`、`utils.py` 等 | 最小侵入改动：可注入 `prompt_template` / `temperature` / `extra_body`；`environment_feedback` 钩子；写入 UTF-8；默认行为逐字回退 |

上游 ACE 的 README 已归档到 [docs/README_ACE.md](docs/README_ACE.md)。

---

## 实验结果摘要

28 条经校准的硬任务（`hard_plate` / `hard_housing`），16k token 预算，DeepSeek `deepseek-flash`（thinking=high）。
B3/B4 为干净 20 条适应集、2 次重复；B0–B2 不涉及适应，3 次重复。

| 组 | 记忆 / 反馈 | 约束满足率 |
|---|---|---|
| B0 | 无记忆 | 0.690 ± 0.149 |
| B1 | 静态手写规则 | 0.667 ± 0.041 |
| B2 | 检索笔记快照 | 0.595 ± 0.197 |
| B3 | ACE Playbook + 纯文本反思 | 0.768 ± 0.126 |
| **B4** | **CAD Playbook + 几何证据** | **0.911 ± 0.076** |

- B0 → B4：18 修好 / 1 弄坏（p < 0.0001）；B3 → B4：12 修好 / 4 弄坏（p = 0.038）
- 消融：去 applicability（A2）0.857、去整理机制（A3）0.929，与 B4 差异均不显著（如实报告）
- 跨族迁移：plate → housing 1.000（强），housing → plate 0.667（无收益，不对称）

完整表格与逐任务结果见 [docs/RESULTS.md](docs/RESULTS.md)、[docs/RESULTS_ABLATION.md](docs/RESULTS_ABLATION.md)、
[docs/RESULTS_XFAM.md](docs/RESULTS_XFAM.md)；实验设计见 [docs/EXPERIMENT_DRAFT.md](docs/EXPERIMENT_DRAFT.md)。

---

## 仓库结构

```
ace4cad/
├── ace/                  # ACE 核心（Generator / Reflector / Curator / ACE 循环 / 检索）
├── cadkit/               # [新增] CAD 确定性几何层
│   ├── geometry_inspector.py  # OCCT 检查：有效性 / 体积 / 包围盒 / 圆柱凸凹 / 通盲
│   ├── features.py            # 孔规格、拓扑、壁厚派生
│   ├── validator.py           # Level 0–3 判分（构造不变）
│   ├── executor.py / runner.py / sandbox.py  # 子进程执行 + AST 白名单 + 产物
│   ├── evidence.py            # 证据报告 + 给 Reflector 的可引用 brief
│   ├── step_io.py / task_schema.py
├── eval/
│   ├── cad/              # [新增] ACE 适配层
│   │   ├── run.py             # 统一入口（B0–B4 / 消融开关）
│   │   ├── data_processor.py  # 执行缓存、判分模式、反馈钩子
│   │   ├── reflection.py / curator.py / playbook.py / metrics.py / baselines.py
│   │   ├── prompts/           # CAD Generator / Reflector / Curator 提示词
│   │   └── data/              # 36 条合成种子任务 + 配置
│   └── finance/, mind2web*/   # 上游 ACE 自带基准（非 CAD 主线）
├── app/                  # [新增] Web UI（server.py / pipeline.py / static/ / seed/）
├── scripts/              # [新增] 生成 / 筛选 / 导入 / 实验矩阵 / 结果表 / 演示
├── configs/
│   ├── llm/              # deepseek_flash_high.json（8k）、deepseek_flash_high_32k.json（32k）
│   └── playbooks/        # 初始 / 静态规则 / 检索笔记模板
├── tests/cad/            # [新增] 263 个测试
├── docs/                 # 计划书、阶段进度、方法/实验草稿、结果表、APP.md、上游 README
├── requirements.txt      # [新增] 运行时依赖
├── requirements-dev.txt  # [新增] 测试 + 可选扩展
└── .env.example          # API key 模板
```

---

## 环境要求与安装

### 环境要求

- **Python 3.11**（开发环境为 3.11.18；`cadquery 2.8.0` 的官方 wheel 覆盖 Windows / Linux / macOS）
- 依赖：`cadquery==2.8.0`（自动安装 `cadquery-ocp 7.9.3.1.1`、`numpy`、`scipy`、`nlopt`、`numba` 等）、
  `openai`、`python-dotenv`、`tiktoken`、`aiohttp`
- 不需要 GPU
- 已在 **Windows 11 + conda** 上完整验证；Linux/macOS 理论可用但未实测
- 一个 **DeepSeek API Key**（走 OpenAI 兼容接口；也可在 `configs/llm/` 里换成其他兼容服务）

### 安装步骤（conda，推荐）

```bash
git clone https://github.com/yinchangguwang/ace4cad.git
cd ace4cad

conda create -n cad_agent python=3.11 -y
conda activate cad_agent

python -m pip install --upgrade pip
python -m pip install -r requirements.txt

# 可选：跑测试 / 使用可选扩展
python -m pip install -r requirements-dev.txt
```

> Windows PowerShell 若尚未初始化 conda，可先执行 `conda init powershell` 后重开终端；
> 或者直接用完整路径：`C:\ProgramData\anaconda3\envs\cad_agent\python.exe`。

### 安装步骤（venv，不使用 conda）

```bash
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# Linux / macOS:
source .venv/bin/activate

python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

> `cadquery` 的下载体积较大（含 OCCT 绑定，数百 MB）；国内网络可用镜像：
> `python -m pip install -i https://pypi.tuna.tsinghua.edu.cn/simple -r requirements.txt`。
> 安装完成后可自检：
> `python -c "import cadquery, OCP, openai, dotenv, aiohttp, tiktoken; print('ok', cadquery.__version__)"`

> **注意**：仓库上游自带的 `pyproject.toml` / `uv.lock` 是原版 ACE 的依赖描述，**不包含 CAD 依赖**；
> 请以 `requirements.txt` 为准。`requirements-dev.txt` 中的 faiss / sentence-transformers / together /
> sambanova / datasets 是可选扩展（子弹点分析器、其他供应商、上游其他基准），不影响 CAD 主流程。

---

## 配置 API Key

```bash
# Windows:
copy .env.example .env
# Linux / macOS:
cp .env.example .env
```

编辑 `.env`，至少填写：

```dotenv
DEEPSEEK_API_KEY=sk-xxxxxxxx
# 可选：代理/镜像端点（默认 https://api.deepseek.com/v1）
# DEEPSEEK_BASE_URL=https://api.deepseek.com/v1
```

LLM 设置位于 `configs/llm/`：

| 文件 | 用途 |
|---|---|
| `deepseek_flash_high.json` | 默认：`deepseek-flash` + `thinking=enabled` + `reasoning_effort=high`，`max_tokens=8192` |
| `deepseek_flash_high_32k.json` | 长任务（32k）。8k 下约一半长任务会撞上限返回空内容 |

`docs/APP.md` 和实验脚本会默认读取 `.env`；`.env` 已被 git 忽略，**不要提交**。

---

## 使用方式一：Web UI（前端）

### 启动

```powershell
python -m app.server --port 8000
```

（或指定缓存/状态目录：`python -m app.server --port 8000 --state-dir app\state`；
`--reseed` 用最新已适应快照覆盖应用 Playbook）

打开 <http://127.0.0.1:8000/>。

### 界面功能

- 左侧：自然语言输入框、示例提示、**在线更新 Playbook** 开关、模型档位（8k / 32k）、**尝试上限（1–5，默认 3）**、
  生成按钮（`Ctrl+Enter`）、实时进度阶段、结果徽标、历史记录（点击可回看）
- 顶部：**「历史记录」按钮**（弹出列表）——每条显示一次以往执行的时间、通过状态与输入摘要（截断加省略号）；
  点击任意条目即可回看该次的输入、CadQuery 代码、3D 模型与检查结果；每条记录右上角 `×` 可删除该条
  （删除其记录与程序/模型/日志文件；**Playbook 中已经学到的经验保留**）
- 顶部：**「实验案例」按钮**——打开 `/experiments` 页面，浏览 `results/` 里实验的每一条适应/测试案例：
  自然语言描述、模型结果 vs Ground Truth（程序与 3D 渲染并排）、逐项检查与失败原因，以及适应阶段的
  反思/整理经验（测试案例显示所引用的 Playbook 条目）
- 右侧：**3D 预览**（左键旋转 / 右键平移 / 滚轮缩放，含线框、自适应视图、重置视角）；
  标签页：**CadQuery 代码**（语法高亮，可下载 `.py` / `.step`）、**几何检查**（逐项 PASS/FAIL、期望/实际值）、
  **Playbook 更新**（本次新增/修改条目与反思摘要）

### Playbook 的 offline → online adaptation

- **offline adaptation（实验阶段）**：`scripts/run_experiment.py` / `eval.cad.run` 在任务集上迭代更新
  Playbook，得到已适应快照（`results/.../final_playbook.txt`）。
- **首次打开应用**：`app/pipeline.py` 用仓库内 `app/seed/playbook.txt` 快照初始化（当前是 FutureCAD-50
  warm-start B4 r1 的 final_playbook，77 条经验，连同 meta/audit 一起提交；仅当该快照缺失时才回退到
  `results/experiment_clean20/...`）。`--reseed` 会恢复这份种子。
- **online adaptation（使用阶段）**：每次尝试 = 一次 ACE step：Generator → 沙箱执行 → 几何检查 →
  证据 brief → Reflector（引用校验）→ Curator（去重/晋升/淘汰/剪枝）→ 写回 `app/state/playbook.txt`；
  失败会自动带着 reflection 与更新后的 Playbook 重试，直到通过或达到「尝试上限」。
- **隔离**：应用状态全部在 `app/state/`；实验产物在 `results/`；两者互不读写。
  用户使用**不会改变**任何已跑实验的结果。若要用应用学到的新经验做实验，需要显式把
  `app/state/playbook.txt` 作为 `--initial_playbook_path` 传入。

**产物与记录**：应用状态全部在 `app/state/`——`runs_index.jsonl`（每次成功请求的输入、程序、检查结果、Playbook 操作等）、
`runs/`（程序/STEP/STL/几何报告）、`llm_logs/<run_id>/`（原始 prompt/response）、`errors.jsonl`（失败请求）；
每一条历史记录都能在界面的「历史记录」里回看。更细的说明见 [docs/APP.md](docs/APP.md)。

---

## 使用方式二：命令行（后端 / 实验）

> 以下命令都在仓库根目录执行。Windows 下请把 `python` 换成本环境解释器
> （如 `C:\ProgramData\anaconda3\envs\cad_agent\python.exe`）。

### 1）快速试跑（用仓库自带的 36 条合成任务，无需额外数据）

```bash
python -m eval.cad.run \
  --task_name cad_seed --mode eval_only \
  --data_config eval/cad/data/cad_config.json \
  --save_path results/quickstart \
  --playbook-mode none --no-reflection --limit 2
```

产物在 `results/quickstart/`（`cad_runs/` 每次运行的代码、STEP、几何报告；`cad_execution_summary.json`）。
`--limit 2` 只跑 2 条以节省调用，去掉 `--limit` 则跑全部 9 条测试任务。

### 2）运行 B0–B4 实验矩阵（含适应 + 评测）

```bash
python scripts/run_experiment.py \
  --out results/seed_demo \
  --groups B0,B1,B2,B3,B4 --repeats 1 --limit 9 \
  --test-config eval/cad/data/cad_config.json --test-task-name cad_seed \
  --adapt-config eval/cad/data/cad_config.json
```

- B0/B1/B2 不涉及适应，只做 `eval_only`；B3/B4 先在 `train`/`val` 上离线适应，再在 `test` 上评测。
- 支持 `--resume`（续跑已完成重复）、`--dry-run`（只打印命令）。
- 结果汇总：

```bash
python scripts/build_results.py --out results/seed_demo \
  --title "Seed demo" --test-config eval/cad/data/cad_config.json
```

### 3）生成 / 筛选 / 校准任务

```bash
# 生成 200 条（15 个族 × 参数 × 3 种指令风格），输出 train/val/test 与 generated_config.json
python scripts/generate_tasks.py --out data/curated --count 200 --seed 7

# 合并各 split 后筛选（G2 文本一致性 / G3 去重 / G4 可解性 / G4b 预算）
python scripts/filter_tasks.py \
  --input data/curated/generated_all.jsonl \
  --out data/curated --name generated \
  --attempts 3 --max-tokens 16384 --keep-min 0.32 --keep-max 0.68
```

> 难度校准必须与实验**同预算**：对每条候选在实验 token 预算下跑 3 次，只保留通过率 1/3–2/3 的任务；
> 撞上限的任务会被 `infeasible_budget` 剔除。`generated_all.jsonl` 可把 `generated_{train,val,test}.jsonl`
> 顺序拼接（PowerShell：`Get-Content generated_train.jsonl,generated_val.jsonl,generated_test.jsonl > generated_all.jsonl`）。

### 4）闭环演示

```bash
python scripts/demo_closed_loop.py --out results/demo --limit-train 2 --limit-test 2
```

### 5）导入外部数据（可选）

外部 Text-to-CadQuery 数据为 **CC BY-NC-SA 4.0**（仅非商业），需自行下载并遵守原许可；
导入脚本：`scripts/import_external_tasks.py`（详见 [docs/DATA_PIPELINE.md](docs/DATA_PIPELINE.md)）。
派生数据（`data/external/`、`data/curated/`）默认被 `.gitignore` 忽略，不随仓库分发。

**查看某个案例与 ground truth 的对比**（实验产物）：

```bash
python scripts/show_task_result.py --summary results/clean_main/B4/r1/eval/cad_execution_summary.json
python scripts/show_task_result.py --summary results/clean_main/B4/r1/eval/cad_execution_summary.json \
  --task-id gen-hard_housing-0002 --tasks data/curated/hard_test30.jsonl
```

完整流程见 [docs/PROGRESS.md](docs/PROGRESS.md) 与 [docs/PHASE7_PLAN.md](docs/PHASE7_PLAN.md)。

---

## 测试

```bash
python -m pip install -r requirements-dev.txt
python -m pytest tests/cad -q
```

当前结果：**263 passed**（不访问网络；个别用例会启动 CAD 子进程，整套约 1 分钟）。

---

## 数据说明

| 路径 | 是否随仓库提交 | 说明 |
|---|---|---|
| `eval/cad/data/cad_seed_*.jsonl` | ✅ | 36 条合成种子任务（18/9/9），GT 由内核测量 |
| `eval/cad/data/external_t2cq_*.jsonl` | ❌ | Text-to-CadQuery 派生（CC BY-NC-SA，需自行生成） |
| `data/external/`、`data/curated/` | ❌ | 导入数据、生成/筛选后的任务（脚本可重建） |
| `results/` | ❌ | 实验产物（按需重跑） |
| `app/state/` | ❌ | Web 应用状态（Playbook、运行历史） |
| `app/seed/` | ✅ | 默认种子 Playbook 快照（77 条经验，FutureCAD-50 warm-start B4 r1 适应结果，2026-12-17） |

任务格式（JSONL）与判分字段见 [cadkit/task_schema.py](cadkit/task_schema.py) 和 [docs/DATA_PIPELINE.md](docs/DATA_PIPELINE.md)；新数据的放置、模板与校验见 [docs/TASK_FORMAT.md](docs/TASK_FORMAT.md)。

---

## 文档导航

| 文档 | 内容 |
|---|---|
| [docs/ACE4CAD_CAD领域适配科研计划书.md](docs/ACE4CAD_CAD领域适配科研计划书.md) | 研究定位、研究问题、路线图 |
| [docs/EXPERIMENT_DRAFT.md](docs/EXPERIMENT_DRAFT.md) | 实验章节草稿（设置、主结果、消融、失败类型、成本、有效性威胁） |
| [docs/METHOD_DRAFT.md](docs/METHOD_DRAFT.md) | 方法章节草稿（架构、判分、证据 brief、Playbook、工程细节） |
| [docs/RESULTS.md](docs/RESULTS.md) | 主结果表（由产物生成） |
| [docs/RESULTS_ABLATION.md](docs/RESULTS_ABLATION.md) | 消融表 |
| [docs/RESULTS_XFAM.md](docs/RESULTS_XFAM.md) | 跨族迁移 |
| [docs/RESULTS_FUTURECAD.md](docs/RESULTS_FUTURECAD.md) | FutureCAD-50 warm-start B4 实验（单方法、2 重复、无对照） |
| [docs/APP.md](docs/APP.md) | Web 应用使用说明与架构 |
| [docs/PROGRESS.md](docs/PROGRESS.md) | 分阶段进度与关键发现（含踩过的坑） |
| [docs/DATA_PIPELINE.md](docs/DATA_PIPELINE.md) | 数据规模、质量门 G1–G4b、LLM 用法 |
| [docs/TASK_FORMAT.md](docs/TASK_FORMAT.md) | 数据集位置、任务 JSONL 格式与模板、新数据放置与校验 |
| [docs/PHASE7_PLAN.md](docs/PHASE7_PLAN.md) | Phase 7 实验计划与预算 |
| [docs/README_ACE.md](docs/README_ACE.md) | 上游 ACE 原始 README（归档） |

---

## 常见问题

**Q: 安装后 `import cadquery` 报错找不到 OCP？**
确认用 `requirements.txt` 安装（`cadquery-ocp` 是 `cadquery` 的依赖）；Python 版本要用 3.11（或 3.10–3.12）。

**Q: 运行时提示 `DEEPSEEK_API_KEY` 未找到？**
仓库根目录需要有 `.env` 且包含 `DEEPSEEK_API_KEY=...`；所有入口都会自动加载它。也可直接设置同名环境变量。

**Q: Web UI 生成很久后程序为空、显示 no_result 或未通过检查？**
常见原因是该档位的 `max_tokens` 被思考过程用尽（在 `app/state/llm_logs/<run_id>/` 的日志里能看到
`response_num_tokens` 等于上限、`response_length: 0`）。切换到「长任务（32k）」后重试；32k 现在是界面默认档位。
另：STEP 往返检查的体积容差已从 1e-6 放宽到 1e-4（复杂圆角/扫掠形状会有约 1e-6 的合法误差）。

**Q: 生成任务时为什么很多任务被 `infeasible_budget` 剔除？**
说明模型在给定 token 预算内写不完（撞上限）；这是"预算"问题而非"能力"问题，筛选时会剔除。提高
`--max-tokens`（如 16384/32768）会减少这类剔除，但会显著增加耗时。

**Q: Windows 控制台出现 `UnicodeEncodeError: 'gbk' codec ...`？**
上游 ACE 会打印 emoji；CAD 入口（`eval/cad/run.py`）、Web 服务（`app/server.py`）启动时已重配 UTF-8 输出。
若在其他脚本中复现，启动前设置 `$env:PYTHONIOENCODING="utf-8"` 即可。

**Q: 应用 Playbook 与实验用的 Playbook 是同一份吗？**
不是。应用有自己的 `app/state/playbook.txt`（从已适应快照初始化，并随在线使用演化）；互不影响。

**Q: 需要联网吗？**
只有 `pip install` 和调用 LLM API 需要网络；Web UI 的 3D 预览依赖已本地 vendored（three.js r160），不访问 CDN。

---

## 致谢与引用

- 上游框架：**ACE — Agentic Context Engineering** (https://github.com/ace-agent/ace)，License: Apache-2.0
- CAD 内核：**[CadQuery](https://github.com/CadQuery/cadquery)** / **OCP**（OpenCASCADE）
- 若在论文/报告中引用本仓库方法，请注明 "ACE4CAD: Geometry-Grounded Reflection for CAD"，并引用 ACE 原文：
  *Agentic Context Engineering: Evolving Contexts for Self-Improving Language Models* (arXiv:2510.04618)
