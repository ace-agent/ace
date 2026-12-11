# Phase 5 实施方案：CAD Playbook 与 Curator

> 前置：Phase 4 已完成（151 passed；真实跑批 2 次反思、26 条 observation、6 条 lesson、0 条被丢弃）。
> 目标：把「通过证据校验的反思」变成**可复用、可审计、可淘汰**的 CAD 经验条目，同时保留官方 Delta 更新机制。
> 不做：对照实验（Phase 6）、Level 3/4 几何约束（Phase 6 之后按需补）。

---

## 1. Phase 4 已经暴露的两个问题

Phase 4 的 offline 跑批（2 条硬任务）产出的 Playbook 里既有**很好的可迁移规则**，也有**任务记忆**：

| 好 | 坏 |
|---|---|
| `extrude cutter symmetrically (both=True)`，否则会切成盲槽 | `For a 60×40×10 plate with an 8 mm wide slot, the removed volume of 2262.654825 mm^3 corresponds to L = 30 mm` |
| `removed volume = bbox_volume - measured_volume` 用于判断贯穿与否 | `volume == 23640.0` 写进代码模板 |
| `cylinder count = N fillets + M holes`，不要把所有圆柱当孔 | `An observed topology of 5 cylinders ... on a 60x40x10 plate` |

结论：**证据让诊断变准了，但没有自动把经验参数化**。Phase 5 要把"参数化 + 适用范围 + 证据"变成结构约束，而不是继续靠 prompt 祈祷。

## 2. 设计

### 2.1 CAD 分节（必须满足 slug ≥3 字母）

`utils.get_section_slug` 对未知分节走「单词首字母」规则，而 `Generator` 的 bullet id 正则是 `\[([a-z]{3,}-\d{5})\]`。因此分节名统一加 `CAD_` 前缀：

| 分节名 | slug | 用途 |
|---|---|---|
| `CAD_DESIGN_RULES` | `cdr` | 设计规范、尺寸/工艺规则 |
| `CAD_MODELING_RECIPES` | `cmr` | 建模步骤模板 |
| `CAD_FEATURE_STRATEGIES` | `cfs` | 孔/槽/凸台/圆角/阵列策略 |
| `CAD_SELECTION_STRATEGIES` | `css` | 面/边的稳定选择方法 |
| `CAD_FAILURE_PATTERNS` | `cfp` | 失败现象与条件 |
| `CAD_RECOVERY_STRATEGIES` | `crs` | 恢复策略 |
| `CAD_KERNEL_KNOWLEDGE` | `ckk` | 内核 API 行为/限制 |
| `CAD_VALIDATION_RULES` | `cvr` | 该类任务应做的检查 |
| `CAD_CASE_MEMORY` | `ccm` | 已验证案例 |

初始模板落在 `configs/playbooks/cad_seed_initial.txt`，作为 `--initial_playbook_path` 的默认值（否则 Curator 写入的新分节会被 `apply_curator_operations` 丢进 `OTHERS`）。

### 2.2 条目格式：正文单行，元数据走 sidecar

**不改官方 Playbook 行格式**（`[id] helpful=N harmful=M :: content`），否则 `parse_playbook_line`、`update_bullet_counts`、`get_playbook_stats` 全部失效。

结构化元数据写到旁路文件 `playbook_meta.jsonl`，每个 bullet 一行：

```json
{"id": "cfs-00003", "type": "feature_strategy",
 "applicability": {"operations": ["cut"], "geometry": ["prismatic_body"], "preconditions": ["through_feature"]},
 "evidence": {"task_ids": ["cad-seed-010"], "refs": ["actual.faces", "failed_checks.volume"], "result": "verified"},
 "confidence": 0.6, "status": "candidate", "version": 1,
 "parametric": true, "created_step": 1}
```

- `helpful/harmful` 仍以官方行内计数为唯一真相，sidecar 不复制（避免双写不一致）；统计时按 id join。
- `status`: `candidate` → `stable` 需要**≥2 个不同 task_id** 的证据；`harmful >= helpful + 2` 时降级为 `retired`（并从 Playbook 行中移除，走确定性 prune）。

### 2.3 Curator 扩展

`Curator.curate()` 返回 `(playbook, next_id, operations, call_info)`，`operations` 里已有 `type/section/content`。扩展方式：

| 文件 | 改动 |
|---|---|
| `eval/cad/prompts/cad_curator.py` | 新 prompt：section 只能取 §2.1 的 9 个 `CAD_*`；content 必须是参数化规则（禁止照抄任务数字）；额外输出 `meta: {type, applicability, evidence_refs, confidence}` |
| `eval/cad/curator.py` | `CadCurator(Curator)`：调 `super().curate()` 后（a）把 `operations` 的 `meta` 写入 sidecar；（b）对 `content` 做参数化检查（见 §2.4）；（c）跑确定性去重与淘汰 |
| `eval/cad/playbook.py` | sidecar 读写、join、去重、晋升/淘汰、统计 |

`ace/ace.py` 不需要再改：注入 `curator=cad_curator` 即可（Phase 3 已支持）。

### 2.4 参数化检查（对抗"任务记忆"）

对每条新 content：

1. 抽出所有数值（正则 `\d+(?:\.\d+)?`）；
2. 若某数值在当前任务的 instruction/constraints 中出现 → 这是**本任务的具体尺寸**，标记 `task_specific_numbers`；
3. 若 content 含 ≥1 个这类数值且没有任何参数化表述（如 `X*Y*Z`、`radius`、`thickness`）→ `parametric = false`。

处理策略（Phase 5 取保守方案）：

- **不删除**（删除会改变 Curator 语义、也难以解释）；
- 在 sidecar 里记 `parametric: false` + `task_specific_numbers`；
- 统计到 `playbook_quality.json`（Phase 6 的指标之一：`non_parametric_entry_rate`）；
- prompt 里明确要求参数化，A/B 对比留到 Phase 6。

### 2.5 确定性去重与淘汰

在 `CadCurator` 里对**新写入**的条目做（不触碰官方既有条目）：

- 归一化 content（小写、去标点、压缩空格），与同分节已有条目计算 token Jaccard；≥0.85 视为重复 → 丢弃新条目并把证据合并到旧条目；
- 每个分节条目上限（默认 40）；超出时按 `(helpful - harmful, -created_step)` 淘汰最低分条目，并从 Playbook 行删除（同时从 sidecar 标 `retired`）；
- 所有操作写入 `playbook_audit.jsonl`（保留原因与动作），便于 Phase 6 分析。

## 3. 逐文件改动

| 文件 | 内容 |
|---|---|
| `configs/playbooks/cad_seed_initial.txt` | 9 个 CAD 分节的空模板 |
| `eval/cad/playbook.py` | sidecar 读写、join、参数化检测、去重、晋升/淘汰 |
| `eval/cad/prompts/cad_curator.py` | CAD Curator prompt（含 `meta` 字段与参数化要求） |
| `eval/cad/curator.py` | `CadCurator` 包装 |
| `eval/cad/run.py` | 默认初始 Playbook 指向 CAD 模板；注入 `CadCurator`；输出 `playbook_quality.json` |
| `tests/cad/test_playbook.py` | slug、sidecar、参数化检测、去重、晋升/淘汰 |
| `tests/cad/test_cad_curator.py` | 假 Curator 返回带 meta 的 operations → 校验 sidecar 与审计日志（不需要 API） |

## 4. 验收标准

1. 初始 Playbook 的 9 个分节都能被 Curator 正确写入（不落到 `OTHERS`），bullet id 形如 `cfs-00001` 且能被 Generator 正则抽取。
2. `playbook_meta.jsonl` 与 Playbook 行**一一对应**（有测试）；删除条目时两侧同步。
3. 参数化检测能识别 Phase 4 里出现的 `23640.0`/`2262.654825` 这类数值并标 `parametric: false`。
4. 相同经验重复写入时被去重（Jaccard 阈值），证据合并而不是产生重复条目。
5. 官方 `pytest tests/cad` 全绿；finance/mind2web 行为不变。

## 5. 风险与对策

| 风险 | 表现 | 对策 |
|---|---|---|
| CAD 分节名拼错 | 条目落 `OTHERS`，学习信号丢失 | 初始模板 + prompt 白名单 + 测试断言 id 前缀 |
| sidecar 与 Playbook 漂移 | 统计失真 | 以 Playbook 行 id 为键，加载时 join，缺行即标 `orphan` |
| 去重过激 | 真实的互补经验被合并 | 只在**新写入**时去重，阈值可配置，审计日志可回放 |
| 淘汰删掉有用条目 | 后续任务性能下降 | 只淘汰低分且 `status != stable` 的条目 |
| 参数化检查误判 | 通用常数（如 `1`、`4`）被标任务特异 | 忽略 ≤2 的整数；只对出现在任务约束里的数值标记 |

## 6. 下一步（Phase 6 预告）

Phase 6 做实验：
- 把种子集扩到 30–40 条，划分 train/val/test（同分布 + 跨任务迁移两部分）；
- 实现 B0–B4 对照组（No Memory / Static Prompt / Retrieved Notes / Text-only Reflection / ACE4CAD Full）；
- 固定模型、`thinking/enabled + high`、temperature 0、`max_tokens`、`test_workers`、每个任务重复次数；
- 指标：执行成功率、几何有效率、约束满足率、跨任务迁移提升、`non_parametric_entry_rate`、Helpful/Harmful、LLM 调用数与 token 成本；
- 输出 `docs/EXPERIMENT_PROTOCOL.md` 与结果表。
