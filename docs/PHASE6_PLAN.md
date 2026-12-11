# Phase 6 实施方案：端到端闭环 + 对照基线骨架

> 前置：Phase 5 已完成。`pytest tests/cad` → 178 passed；真实跑批产出 5 条 CAD 经验，全部落入 `CAD_*` 分节、全部参数化（`non_parametric_rate=0.0`）、证据覆盖率 100%。
> 目标：把「执行→验证→反思→更新→再执行」串成一次可复现的 demo，并把 B0–B4 对照组做成**同一入口的开关**，为 Phase 7 的正式实验打底。
> 不做：完整的 5 组 × 多任务 × 多次重复实验（Phase 7）。

---

## 1. Phase 5 的实测基线

offline（2 条硬任务：贯穿槽 `cad-seed-010`、圆角+孔 `cad-seed-011`）：

| 指标 | 值 |
|---|---|
| 反思 | 2 次，18 observation、5 lesson、0 丢弃 |
| Playbook | 5 条，分布在 `CAD_FEATURE_STRATEGIES`(1)、`CAD_KERNEL_KNOWLEDGE`(1)、`CAD_VALIDATION_RULES`(3) |
| 参数化 | `non_parametric_rate = 0.0`（Phase 4 同类跑批曾把 `23640.0` 写进规则） |
| 证据覆盖 | `evidence_coverage_rate = 1.0` |
| 状态 | 5 条全为 `candidate`（需要第二个任务确认才升 `stable`） |
| Helpful/Harmful 生效 | `cfs-00001 helpful=1`（证明 `CAD_*` slug 能被 Generator 抽到并被 Reflector 打标） |

这说明 **Phase 4 发现的问题（任务特异常数泄漏）已被 sidecar + prompt 明显压制**，但还没做对照，不能宣称。

## 2. 闭环节点与 Demo 设计

一次 demo 要能回答：「Playbook 更新前后，**同一个新任务**的结果是否不同」。

固定脚本 `scripts/demo_closed_loop.py`：

```
1. 加载 8 条训练任务（不含 test），空 CAD playbook
2. offline 适应（1 epoch，curator_frequency=1）
3. 保存 playbook_v0 → adapt → playbook_v1，打印 diff（新增条目 id + 内容 + meta）
4. 在 3 条 test 任务上分别用 playbook_v0 / playbook_v1 评测（eval_only）
5. 输出 before/after 成功率、约束满足率、token 成本、失败类型分布
```

关键实现点：

- 复用 `eval/cad/run.py` 的 `preprocess_data` + `DataProcessor`，但**不要**重复写一套训练循环：脚本内部调用 `ACE.run(mode='offline'|'eval_only')`；
- **必须缓存隔离**：同一程序文本在两次评测中命中缓存会掩盖差异。`DataProcessor` 需要支持 `run_root` 不同 + 可选 `cache=False`，脚本给 before/after 各自独立的 `run_root`；
- 输出 `demo_report.json` + `playbook_diff.md`。

## 3. 对照基线（B0–B4）的实现方式

不改 ACE，全部通过 `eval/cad/run.py` 的开关实现：

| 组 | `--feedback-mode` | `--playbook-mode` | `--reflection` | 说明 |
|---|---|---|---|---|
| **B0 No Memory** | – | `none`（初始 playbook 为空字符串） | off | 无反思、无 Curator |
| **B1 Static Prompt** | – | `static`（固定 CAD 规则文本，来自 `configs/playbooks/cad_static_rules.txt`） | off | 规则一样，但永不更新 |
| **B2 Retrieved Notes** | – | `retrieved`（训练集上产出的经验，只读载入） | off | 有历史经验但不反思 |
| **B3 Text Reflection** | `text`（官方固定句子） | `evolved` | on | ACE 式纯文本反思 |
| **B4 ACE4CAD Full** | `evidence`（几何 brief） | `evolved` | on | 本项目的完整方法 |

新增 CLI：

```
--feedback-mode {text,evidence}      # 控制 environment_feedback 走不走 evidence 钩子
--playbook-mode {none,static,retrieved,evolved}
--no-reflection                      # 跳过 reflector + curator（B0/B1/B2）
```

实现方式：

- `--feedback-mode text` → 在 `DataProcessor` 上临时关闭 `build_environment_feedback`（用 `delattr` 会破坏缓存，改为 `self.feedback_mode` 判断，返回官方句子）；
- `--no-reflection` → 用 `max_num_rounds=0` + `curator_frequency=极大值` 实现，但 `ace.py` 在 `is_correct` 分支仍会调用一次 Reflector，因此更干净的做法是注入一个 `NoOpReflector/NoOpCurator`（返回 `"(empty)"` / 原 playbook），并在 `run.py` 里挂载；
- `--playbook-mode` 只在初始化时选择文本来源，其余流程完全一致 → 保证「同模型、同预算、同数据」。

## 4. 指标与采集

新增 `eval/cad/metrics.py`（纯计算，输入是 run 产物目录）：

| 指标 | 来源 |
|---|---|
| `program_execution_success_rate` | `cad_execution_summary.json` 的 `by_status.success / executions` |
| `valid_shape_rate` | `geometry_report.json` 的 `shape.is_valid` 汇总 |
| `constraint_satisfaction_rate` | `graded_correct / executions`（= ACE accuracy） |
| `failure_type_distribution` | `by_failure_type` |
| `non_parametric_entry_rate` | `playbook_quality.json` |
| `helpful_harmful_ratio` | playbook 行的计数 |
| `llm_calls / prompt_tokens / completion_tokens` | `detailed_llm_logs/*.json` |
| `cad_wall_clock_s` | `execution.json` 的 `child_duration_s` 之和 |
| `retries / empty_responses` | `detailed_llm_logs` 里的 `error` 字段 |

`metrics.py` 输出统一 `metrics.json`，Phase 7 直接聚合。

## 5. 数据集扩充（12 → 30）

当前 12 条太窄（6/3/3），不足以做迁移实验。扩到 30 条（15/7/8），按**任务族**划分，确保 train/test 之间存在「同族不同尺寸」和「跨族」两种迁移：

| 族 | 训练 | 验证 | 测试 | 说明 |
|---|---|---|---|---|
| 基本体/拉伸 | 4 | 1 | 1 | box、cylinder、L 形、阶梯块 |
| 孔 | 3 | 2 | 2 | 中心/阵列/盲孔/沉头孔（`cboreHole`） |
| 圆角/倒角 | 3 | 1 | 2 | 竖边/顶面边、C 倒角 |
| 凸台/凹槽/槽 | 3 | 2 | 2 | 凸台、矩形凹槽、贯穿槽、盲槽 |
| 组合 | 2 | 1 | 1 | 圆角+孔、凸台+孔 |

要求：每条必须是参考程序可跑通、GT 由内核计算；`metadata` 里标注 `family` 与 `difficulty`，便于按族统计。

## 6. 验证顺序

| 步骤 | 命令 | 预期 |
|---|---|---|
| 1 | `pytest tests/cad` | 全绿（178+ 新测试） |
| 2 | `python scripts/demo_closed_loop.py --limit-train 4 --limit-test 2` | 生成 `demo_report.json`、`playbook_diff.md`，可读 |
| 3 | `run.py --playbook-mode none --no-reflection` | B0 基线跑通，playbook 保持空 |
| 4 | 逐一跑 B1–B4（每个 2 条任务） | 5 组配置都能跑，`metrics.json` 字段齐全 |
| 5 | 人工检查 `playbook_diff.md` | 新条目无任务特异常数（`non_parametric_rate` 可量化） |

## 7. 验收标准

1. `demo_closed_loop.py` 一次运行产出 before/after 对比 + playbook diff；
2. B0–B4 五组由同一入口的三个开关组成，除被控变量外**其余配置完全一致**（`run_config.json` 可 diff 验证）；
3. `metrics.json` 覆盖 §4 全部指标，可从产物目录离线重算；
4. 数据集扩到 30 条，`build_seed_tasks.py` 一条命令重建，GT 全部来自内核；
5. 官方 `pytest tests/cad` 全绿，finance/mind2web 不受影响。

## 8. 风险与对策

| 风险 | 表现 | 对策 |
|---|---|---|
| 缓存掩盖 before/after 差异 | 两次评测结果完全相同 | before/after 用不同 `run_root`，并加测试 |
| B0/B1 仍偷偷更新 playbook | 组间差异不可解释 | `NoOpCurator` + `--no-reflection`，跑完断言 playbook 未变 |
| 数据集模板化 | 模型靠记忆数字通过 | 加入尺寸扰动（同族不同参数），评测用未见参数 |
| 反思/生成非确定性（thinking） | 单次结果偶然 | 每任务重复 3 次，报均值±标准差（Phase 7 执行） |
| Provider 限流 | 并发下 429 | 已内置重试；`--test_workers 2` 保守设置 |

## 9. 下一步（Phase 7 预告）

正式实验：B0–B4 × 30 任务 × 3 次重复；消融（去 Validator 证据、去 applicability、去去重/淘汰、仅文本日志）；输出 `docs/RESULTS.md` 与论文图表（成功率、迁移提升、成本、失败类型分布、`non_parametric_entry_rate`）。
