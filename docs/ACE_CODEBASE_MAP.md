# ACE 代码地图（Phase 0 产物）

> 生成依据：本地 `feature/cad-mvp` 分支，基线 commit `82709de`（feat: parallelize ACE ComBEE proposals with LLM reducer）。
> 本文所有路径、类名、函数名、行号均来自本地真实文件；行号会随代码修改漂移，引用时请以函数名为准。

---

## 1. 入口与运行方式

| 任务 | 入口模块 | 说明 |
|---|---|---|
| 金融任务（参考实现） | `eval/finance/run.py` | `python -m eval.finance.run --task_name finer --mode offline --save_path results` |
| Mind2Web 任务 | `eval/mind2web/run.py`、`eval/mind2web2/run.py` | 分别对应两种候选池规模的变体 |
| 核心库 | `ace/__init__.py` | 导出 `ACE`、`ACEBatch`、`Generator`、`Reflector`、`Curator`、`BulletpointAnalyzer` |

注意两点：

1. 任务目录是 **`eval/<task>/`**，不是仓库根目录下的 `finance/`（科研计划书 §3.1 描述的旧结构已过时，本次已修正）。
2. `eval/finance/run.py:192` 把配置路径写死为 `./eval/finance/data/sample_config.json`，因此 **必须在仓库根目录运行** `python -m ...`。

## 2. 模块清单（真实文件）

```
ace/
  ace.py                  # ACE 编排器（离线/在线/仅评测三条主流程）
  ace_batch.py            # ACEBatch：ComBEE 批处理版编排器（新增的批处理/并行提案）
  __init__.py
  core/
    generator.py          # Generator：调 LLM 产出答案 + 引用 bullet_ids
    reflector.py          # Reflector：诊断错误 + 给 bullet 打 helpful/harmful/neutral
    curator.py            # Curator：产出 ADD 操作，应用到 playbook
    bulletpoint_analyzer.py  # 可选：playbook 条目去重/合并（依赖 sentence-transformers + faiss）
  prompts/
    generator.py          # GENERATOR_PROMPT
    reflector.py          # REFLECTOR_PROMPT / REFLECTOR_PROMPT_NO_GT
    curator.py            # CURATOR_PROMPT / CURATOR_PROMPT_NO_GT / CURATOR_OPERATIONS_AGGREGATION_PROMPT
llm.py                    # timed_llm_call：唯一 LLM 出口（重试/超时/JSON mode/日志）
logger.py                 # 5 个日志函数
utils.py                  # initialize_clients / extract_answer / count_tokens / evaluate_test_set
playbook_utils.py         # playbook 解析、计数更新、Curator 操作应用、统计、JSON 抽取
eval/
  finance/{data_processor.py, run.py, data/*.jsonl}
  mind2web/{data_processor.py, prepare_data.py, run.py}
  mind2web2/{...同上...}
docs/                     # 计划书与本文档
```

## 3. 一次任务的真实调用链（offline 模式）

```
eval/finance/run.py:main()
  └─ preprocess_data()                       # load_data + DataProcessor.process_task_data
  └─ ACE(api_provider, generator_model, ...)  # ace/ace.py:33
       └─ utils.initialize_clients()          # utils.py:14  → 3 个 openai.OpenAI 客户端
       └─ Generator / Reflector / Curator     # ace/ace.py:61-63
       └─ _initialize_empty_playbook()        # ace/ace.py:95   固定 7 个 ## 分节
  └─ ACE.run(mode='offline', ...)             # ace/ace.py:166
       ├─ _setup_paths()                      # ace/ace.py:137  建 ace_run_<ts>_<task>_<mode>/
       ├─ _run_test(prefix='initial')         # ace/ace.py:372 → utils.evaluate_test_set
       ├─ _offline_train()                    # ace/ace.py:632
       │    └─ 每个样本 _train_single_sample() # ace/ace.py:422
       │         1. generator.generate(question, playbook, context, reflection="(empty)")
       │            └─ GENERATOR_PROMPT.format(playbook, reflection, question, context)
       │            └─ llm.timed_llm_call()   # llm.py:15
       │         2. utils.extract_answer()    # utils.py:100 → final_answer 字符串
       │         3. data_processor.answer_is_correct(final_answer, target)
       │         4. 若错误：for round in range(max_num_rounds):
       │              extract_playbook_bullets() → reflector.reflect() →
       │              update_bullet_counts() → 重新 generate(reflection=...)
       │         5. 若正确：reflector.reflect() 一次，仅用于给 bullet 打 helpful 标签
       │         6. step % curator_frequency == 0 时：
       │              get_playbook_stats() → curator.curate() →
       │              apply_curator_operations() →（可选）BulletpointAnalyzer
       │         7. 再 generate 一次（post-curate），记录 post_train_result
       ├─ _run_test(prefix='final', playbook=best_playbook)
       └─ 写 final_results.json / final_playbook.txt / best_playbook.txt
```

online 模式（`_online_train_and_test`，`ace/ace.py:877`）：按 `online_eval_frequency` 切窗口，每个窗口先测后训，不做最终单独测试。
eval_only 模式（`ace/ace.py:331`）：只用给定 playbook 跑一次 `_run_test`，**没有反思、没有 Curator**。

## 4. 关键数据契约

### 4.1 样本字典

`process_task_data()` 必须返回形如：

```python
{"context": str, "question": str, "target": str, "others": {...可选...}}
```

- `utils.evaluate_test_set`（`utils.py:202`）与 `evaluate_single_test_sample`（`utils.py:163`）**硬性读取** `task_dict["context"]`、`task_dict["question"]`、`task_dict["target"]` 三个键；缺失会抛异常并计入错误日志。
- `ace/ace.py:459-461` 用 `.get()`，缺键不报错但会传空串。
- 也就是说：**`target` 必须是字符串**。CAD 的约束/参考信息如果想随样本走，只能序列化成字符串（例如 JSON 字符串）放进 `target`。

### 4.2 DataProcessor 三方法

| 方法 | 签名 | 调用位置 |
|---|---|---|
| `process_task_data(raw_data)` | `List[dict] -> List[dict]` | `eval/*/run.py` 的 `preprocess_data` |
| `answer_is_correct(predicted, ground_truth)` | `(str, str) -> bool` | `utils.py:188`、`ace/ace.py:477,542,622`、`ace/ace_batch.py:506,563,609,959` |
| `evaluate_accuracy(out, target)` | `(List[str], List[str]) -> float` | `utils.py:273`、`ace/ace.py:742`、`ace/ace_batch.py` |

**重要坑：`answer_is_correct` 对同一样本会被调用多次。** 测试路径下，`evaluate_single_test_sample` 调一次，随后 `evaluate_accuracy` 为了聚合准确率又对所有 (`pred`, `target`) 重新调一次。CAD 的 `answer_is_correct` 需要真正执行 CAD 程序，因此必须做结果缓存（以 `(predicted, target)` 为键），否则每个样本会执行两次以上。

### 4.3 答案抽取

`utils.extract_answer`（`utils.py:100`）只负责从 LLM 响应里取出 `final_answer` 字段并 `str()` 化。它对任务无感知，且**不能解析嵌套对象**（`str(dict)` 得到 Python repr，不是 JSON）。CAD Generator 的 `final_answer` 必须是一段**字符串**（建议直接放 CadQuery 源码），不要放嵌套 JSON。

### 4.4 Playbook 格式

条目行格式（正则见 `playbook_utils.py:16`）：

```
[<slug>-<5位数字>] helpful=<int> harmful=<int> :: <内容>
```

- 分节用 `## SECTION_NAME`；`_initialize_empty_playbook`（`ace/ace.py:95`）固定生成 7 节：
  `STRATEGIES & INSIGHTS`、`FORMULAS & CALCULATIONS`、`CODE SNIPPETS & TEMPLATES`、`COMMON MISTAKES TO AVOID`、`PROBLEM-SOLVING HEURISTICS`、`CONTEXT CLUES & INDICATORS`、`OTHERS`。
- 新增条目时 section 名会 `lower().replace(' ','_').replace('&','and')`，再经 `utils.get_section_slug`（`utils.py:52`）转成 slug；不在 `slug_map` 里的名字走「取每个单词首字母」规则。
- `apply_curator_operations`（`playbook_utils.py:96`）目前**只实现 ADD**；未知 section 的条目会被塞进 `OTHERS`。

**已实测的坑（对 CAD 有直接影响）**：`Generator._extract_bullet_ids_regex`（`ace/core/generator.py:115`）用正则 `\[([a-z]{3,}-\d{5})\]` 抽取 bullet id，要求 slug **至少 3 个小写字母**。若把分节命名为 `design_rules`/`failure_patterns`/`kernel_knowledge` 等，slug 会变成 `dr`/`fp`/`kk`（2 字母），导致 Generator 引用的 bullet id 全部抽取失败 → Reflector 永远拿到「(No bullets used)」，helpful/harmful 机制失效。CAD 分节名必须让首字母缩写 ≥3 位（例如 `cad_design_rules` → `cdr`）。详见 `docs/PHASE1_PLAN.md` 与科研计划书 §5。

## 5. CAD 接入点（可复用 vs 必须新增）

| 能力 | 现状 | CAD 适配方式 |
|---|---|---|
| LLM 调用（重试/超时/JSON/日志/计费） | `llm.timed_llm_call` 完整可用 | **直接复用**，不新增客户端；`utils.initialize_clients` 已新增 `deepseek` 分支（OpenAI 兼容端点） |
| 三角色编排 | `ace/ace.py` `_train_single_sample` 完整 | 复用；只需两处最小钩子（见 §6） |
| Playbook 存储/解析/计数/统计 | `playbook_utils.py` 完整 | 复用；新增 CAD 分节名即可 |
| Curator Delta 更新 | 只有 ADD 生效 | 复用；CAD 经验靠 ADD + 后续剪枝 |
| 评测编排 | `utils.evaluate_test_set` 基于线程池 | 复用，但 CAD 需降低 `test_workers`（默认 20 会并发 20 个 CAD 子进程） |
| 执行 CAD 程序 | **不存在** | 新增 `cadkit/executor.py` + 子进程沙箱 |
| 几何/拓扑检查 | **不存在** | 新增 `cadkit/geometry_inspector.py`（OCP） |
| 约束验证与证据报告 | **不存在** | 新增 `cadkit/validator.py`、`cadkit/evidence.py` |
| CAD 专用 prompt | **不存在** | 新增，通过实例注入而非改全局 prompt |
| CAD 数据/任务集 | **不存在** | 新增 `eval/cad/data/*.jsonl` |

## 6. 必须做的最小核心改动（Phase 3/4 才实施，现在只登记）

1. **注入自定义三角色实例**：`ACE.__init__`（`ace/ace.py:33-63`）内部硬编码构造 `Generator/Reflector/Curator`。加 3 个可选参数 `generator=None, reflector=None, curator=None`，传入即用、不传保持默认，向后兼容。
2. **几何证据 → Reflector 的通道**：`ace/ace.py:515` 与 `560` 把 `environment_feedback` 写死为 `"Predicted answer does not match ground truth"` / `"Predicted answer matches ground truth"`；`ace/ace_batch.py:535,579` 同样写死。改造方式：在 `utils.py` 增加 `build_environment_feedback(data_processor, question, prediction, target, is_correct) -> str`，若 `data_processor` 提供该方法则使用其返回值，否则回退到原字符串。**只改调用点，不改语义。**

这两处都不改变三角色分工，也不影响 finance/mind2web 的既有行为。
