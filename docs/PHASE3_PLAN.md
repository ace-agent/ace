# Phase 3 实施方案：接入 Generator（CAD 程序生成）

> 前置：Phase 1（`cadkit/` 几何验证）、Phase 2（任务 schema + 受控执行）已完成，`pytest tests/cad` 91 passed。
> 目标：让 ACE 的 **Generator** 生成「计划 + 分段 CadQuery 程序」，由 Phase 2 的 Executor 执行并验证，**先跑通单轮闭环（生成→执行→评分）**，暂不做反思与 Playbook 更新（那是 Phase 4/5）。
> 环境：conda `cad_agent`；LLM 用 `configs/llm/deepseek_flash_high.json`（三个角色统一 `deepseek-flash` + `thinking=enabled` + `reasoning_effort=high` + `temperature=0`）。

---

## 1. 本阶段要解决的问题

当前缺口有三个，且都不是「写 CAD 代码」的问题：

1. **`llm.timed_llm_call` 无法传 `extra_body`** → 思考模式/强度无法写进实验配置（已确定要固定为 enabled/high）。
2. **ACE 内部硬编码构造三个 Agent**（`ace/ace.py:61-63`）→ CAD 专用 prompt 无法注入，除非改全局 prompt（会污染 finance/mind2web）。
3. **ACE 的 `answer_is_correct(predicted, target)` 只吃字符串**（`utils.py:188`）→ 需要把「执行 + 几何验证」藏在这个接口后面，并且**必须缓存**（该方法对同一样本会被调用 ≥2 次）。

## 2. 设计：数据流

```
eval/cad/data/*.jsonl   (CadTask)
  └─ DataProcessor.process_task_data() -> {context, question, target}
        question = instruction + 约束列表（人读）
        context  = 任务 JSON（Curator 也会看到）
        target   = 约束 payload 的 JSON 字符串（唯一评分依据）

ACE.run(mode='eval_only'|'offline')
  └─ Generator(CAD prompt) -> JSON{reasoning, plan, bullet_ids, final_answer=<CadQuery 源码>}
       └─ utils.extract_answer() 取 final_answer（字符串）
  └─ DataProcessor.answer_is_correct(program, target)
        ├─ 解析 target -> constraints/tolerances/units
        ├─ cadkit.executor.execute_program(program, task=..., workdir=runs/<task>/<sha>)
        ├─ cadkit.validator 已在 executor 内评分 -> constraints.passed
        └─ 返回 bool（并缓存完整证据，供 Phase 4 的 Reflector 使用）
  └─ AceEvalResults -> accuracy / execution stats
```

**评分定义（第一阶段）**：`constraints.passed is True` **且** `status == "success"` 才算正确。执行成功但几何不符 → 不算正确；几何无法验证（超时/崩溃）→ 不算正确。

## 3. 需要改动的文件（按顺序）

### 3.1 `llm.py`：透传 `extra_body`

```python
def timed_llm_call(..., use_json_mode=False, extra_body: Optional[dict] = None):
    ...
    if extra_body:
        api_params["extra_body"] = dict(extra_body)
```

- 默认 `None`，对 finance/mind2web 零影响。
- 只加这一个参数，不改重试逻辑。

### 3.2 `ace/core/*.py` + `ace/ace.py`：注入而非重写

| 文件 | 改动 |
|---|---|
| `ace/core/generator.py` | `__init__(..., extra_body=None)`；`generate()` 调 `timed_llm_call(..., extra_body=self.extra_body)`；新增 `prompt_template` 可选参数（默认 `GENERATOR_PROMPT`） |
| `ace/core/reflector.py` | 同上（`prompt_template` 默认 `REFLECTOR_PROMPT`/`REFLECTOR_PROMPT_NO_GT`，CAD 版 Phase 4 再传） |
| `ace/core/curator.py` | 仅 `extra_body` 透传（prompt 暂不动） |
| `ace/ace.py:33-63` | `ACE.__init__(..., generator=None, reflector=None, curator=None, extra_body=None)`；传入实例优先，否则按原逻辑构造并带上 `extra_body` |

> 这一组改动是**向后兼容的最小钩子**：不传参数时行为与官方完全一致。

### 3.3 `eval/cad/prompts/cad_generator.py`：CAD Generator prompt

要求输出 JSON：

```json
{
  "reasoning": "...",
  "plan": [{"segment": 1, "goal": "create base body", "api": ["box"]}],
  "bullet_ids": ["cds-00001"],
  "final_answer": "import cadquery as cq\nresult = cq.Workplane(\"XY\").box(60,40,10)\n"
}
```

prompt 内必须写死的硬约束（否则生成代码会被 policy 拒绝）：

- 最终几何必须赋给变量 **`result`**；
- 只允许 `import cadquery as cq`（和 `math`），**禁止** `import os/sys/pathlib/open()`；
- 单位统一 mm，坐标系为「零件中心在原点、面法向沿 X/Y/Z」；
- 不要写文件、不要 `print`、不要 `exec/eval`；
- 只输出 JSON，程序写在 `final_answer` 字符串里（换行用 `\n`）。

**注意**：prompt 里只描述 API 用法与几何惯例，**不塞** CAD 领域经验条目 —— 经验应来自 Playbook（Phase 5），否则 B0/B1 对照组失去意义。

### 3.4 `eval/cad/data_processor.py`：CAD 版 DataProcessor

```python
class DataProcessor:
    def __init__(self, task_name, dataset_path, run_root, timeout_s=120, cache=True): ...
    def process_task_data(self, raw_data): ...          # CadTask -> sample dict
    def answer_is_correct(self, predicted: str, target: str) -> bool: ...
    def evaluate_accuracy(self, out: List[str], target: List[str]) -> float: ...
```

关键实现点：

1. **缓存**：`self._cache[(predicted, target)] = result`，`threading.Lock` 保护。`answer_is_correct` 与 `evaluate_accuracy` 都会命中缓存，避免重复执行 CAD。
2. **任务还原**：`target` 里已有 `task_id/constraints/tolerances/units`，可直接构造 `CadTask(task_id=..., instruction="", ...)` 交给 executor；不需要全局任务表。
3. **运行目录**：`runs/<task_id>/<program_sha256 前 12 位>/`，重复运行可复用（同一程序→同一目录，可覆写）。
4. **证据留存**：把 `execute_program` 的返回值存到 `self._evidence[(predicted, target)]`，Phase 4 的 `environment_feedback` 钩子直接取。
5. **异常兜底**：`answer_is_correct` 内部 try/except，任何异常都返回 False 并记录，不能让一个坏样本打断整个评测。

### 3.5 `eval/cad/run.py`：任务入口

仿 `eval/finance/run.py`，但：

- `--api_provider` 的 `choices` 加上 `deepseek`（只在新入口加，不动 finance）；
- 新增 `--llm_profile configs/llm/deepseek_flash_high.json`，读取后填 `generator_model/reflector_model/curator_model/temperature/extra_body`；
- `test_workers` 默认 **4**（不是 20）：每个样本会起一个 CAD 子进程，20 并发会互相抢 CPU；
- 其余参数（mode/save_path/max_num_rounds/curator_frequency/...）与 finance 保持一致。

### 3.6 数据集：20 条种子任务

`eval/cad/data/{train,val,test}.jsonl`，先用纯数据文件，不用 HuggingFace：

| 类别 | 数量 | 示例 |
|---|---|---|
| 基础实体 | 4 | 60×40×10 长方体、圆柱、L 形拉伸 |
| 孔 | 5 | 中心通孔、4×M6 阵列孔、沉头孔（后续） |
| 圆角/倒角 | 5 | 竖边圆角 r3、顶面边圆角、倒角 C2 |
| 凸台/凹槽 | 4 | 中心凸台、矩形槽 |
| 多步组合 | 2 | 圆角+孔、凸台+孔 |

落地方式：写 `scripts/build_seed_tasks.py`，用**参考程序**（`examples/cad/programs/` 风格）在内核里跑出 GT 体积/包围盒，再写入 JSONL —— GT 由内核产生，不手写数字。每个任务带 `metadata.ground_truth_method`。

## 4. 验证顺序（每步都能独立跑）

| 步骤 | 命令 | 预期 |
|---|---|---|
| 1. `extra_body` 生效 | 小脚本：传 `thinking:disabled` 调一次，`reasoning_content` 为空 | 证明参数到达 API |
| 2. CAD prompt 产出合规程序 | 1 个任务 + `eval_only`，`test_workers=1` | 程序通过 `check_program_source`，执行成功 |
| 3. 3 个任务冒烟 | `mode=eval_only`，`test_workers=1` | accuracy 有值；`runs/` 下 3 套产物；无异常 |
| 4. 缓存生效 | 同一样本被评两次，`runs/` 时间戳只增加一次 | 不重复执行 |
| 5. 失败分类 | 故意给一个 `fillet(500)` 程序 | `kernel_operation_failed`，评分 False |

## 5. 验收标准

1. `pytest tests/cad` 仍全绿（91+）。
2. `python -m eval.cad.run --mode eval_only` 能在 3 条任务上跑通，产出 `final_results.json` 与逐样本证据。
3. 每个样本都能追到：程序源码、STEP、execution.json、geometry_report.json。
4. 不修改 finance/mind2web 的任何行为（`git diff` 只包含 3.1–3.5 列出的位置）。
5. LLM 调用日志里能看到 `extra_body` 生效（思考 token 计入 usage）。

## 6. 风险与对策

| 风险 | 表现 | 对策 |
|---|---|---|
| LLM 生成不合规代码（`import os`、`print`、`open`） | `forbidden_api` 直接判错 | prompt 硬约束 + 把 policy 拒绝原因作为 Phase 4 的反思输入 |
| 程序把结果赋给别的变量名 | `no_result` | prompt 强调 `result`，并把错误类型写进 reflection |
| 代码里 JSON 转义出错 | `extract_answer` 拿到截断源码 → `syntax_error` | prompt 给出完整示例；必要时对 `final_answer` 做反转义修复（先不做） |
| 思考 token 挤占输出 | `content` 空 → `INCORRECT_DUE_TO_EMPTY_RESPONSE` | `max_tokens=8192`；监控空响应比例 |
| 并发子进程过多 | 机器卡死/超时 | `test_workers=4`，executor 超时默认 120 s |
| 圆角与孔都是 r3 圆柱面 | 约束无法区分 | Phase 4 之前只用体积/包围盒做 Level 3；孔位检查单独设计（见 §7） |

## 7. 已知研究性问题（Phase 3 不解决，但要记录）

1. **圆柱面半径不足以识别孔**：`fillet r=3` 与 `hole d=6` 产生的圆柱面半径都是 3.0 mm，`cad-fillet-hole-001` 因此有 5 个 r=3 圆柱面。识别孔需要轴向、面范围（贯穿/沉孔）、与平面的邻接关系，甚至拓扑图。
2. **体积是强信号但不是唯一信号**：本阶段约束以 `expected_solid_count + bbox + volume` 为主，等价类任务（同体积不同形状）会误判，需在 Phase 4 引入 Level 4 比较（Hausdorff/表面距离）。
3. **`expected_checks` 不可信**：Generator 只能声明「它以为该检查什么」，真实判定必须由 `cadkit.validator` 做。

## 8. 下一步（Phase 4 预告）

Phase 4 把 `execute_program` 产出的 `geometry_report.json` 接进 Reflector：`utils.build_environment_feedback()` 钩子（`ace/ace.py:515,560`、`ace/ace_batch.py:535,579`）+ CAD Reflector prompt（`observations / hypotheses / lessons / evidence_refs / confidence`），让反思建立在几何事实上而不是 LLM 的自我评价上。这是论文的核心机制（Geometry-Grounded Reflection）。
