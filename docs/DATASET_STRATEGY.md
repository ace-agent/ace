# 数据集策略与后续任务形态（调研结论）

> 本文回答四个问题：现在的数据从哪来、要不要用开源数据集、现在的任务到底是什么形态、Playbook 里的经验能迁移到哪。结论基于 2026-12-11 的联网核实 + 本地代码事实。外部数据集信息可能变化，使用前必须重新确认下载与许可。

---

## 1. 现在的数据集是自己的

- 全部由 `scripts/build_seed_tasks.py` 生成：**我手写 30 条参考 CadQuery 程序**，脚本在内核里执行并测量 GT（solid 数、bbox、volume），再写成 5 个任务族（basic / hole / fillet / cut / combo）的 JSONL。
- 没有任何外部数据；`metadata.ground_truth_method` 记录 "kernel measured"。
- 优点：任务与判分完全受控、许可干净、GT 可复算、难度可调。
- 缺点：规模小、由同一人设计（有偏）、族内多样性有限、**外部有效性弱** —— 审稿人会问「是不是只对你自己的题有效」。

## 2. 开源数据集：有，而且有「直接可用」的

### 2.1 直接可用（已是 CadQuery 代码或可派生任务约束）

| 数据集 | 规模 | 形态 | 许可 | 我们的用法 |
|---|---|---|---|---|
| **UniCAD** <br>[arxiv 2606.05058](https://arxiv.org/html/2606.05058v2) | 多任务统一基准 | **全部转成 CadQuery 脚本**（JSON→CadQuery，99.2% voxel overlap），含 text→CAD、image/sketch/point→CAD、CAD QA | **CC BY 4.0**（最宽松） | 最贴合我们的输出空间；需确认「will release」是否已落地；以 sketch-extrude 为主，难度偏低，仍需筛选 |
| **Text-to-CadQuery** <br>[GitHub](https://github.com/Text-to-CadQuery/Text-to-CadQuery) · [arxiv 2505.06507](https://arxiv.org/html/2505.06507) | ~170k text–CadQuery 对 | 在 Text2CAD 上补 170k 条 CadQuery 标注（模型生成 + 几何校验），仓库提供 `CadQuery.zip` | 继承 Text2CAD：**CC BY-NC-SA 4.0**（仅非商业、相同方式共享） | 直接给「文本 + CadQuery 代码」；需要注意它是**模型标注**而非纯确定性翻译，且同样偏 sketch-extrude |
| **CAD-Recode** <br>[arxiv 2412.14042](https://ar5iv.labs.arxiv.org/html/2412.14042) | ~1M 生成的 CadQuery 片段 | 点云→CadQuery 的训练数据生成管线 | 见仓库 | 可作「程序先验」语料，但无文本标注 |

### 2.2 需要转换，但价值很高（特征/历史方向）

| 数据集 | 规模 | 形态 | 许可 | 用途 |
|---|---|---|---|---|
| **Fusion 360 Gallery** <br>[GitHub](https://github.com/AutodeskAILab/Fusion360GalleryDataset) | Reconstruction 8,625 / Segmentation ~35k | 重建：人工建模操作序列；分割：**逐面标注所建特征（Extrude/Fillet/Chamfer…）** | Autodesk 研究许可（需读条款） | 特征提取（分割 GT）、历史恢复（序列 GT） |
| **MFCAD++** | 59,655 模型 / 24 类机加工特征 | 逐面特征标签 | 研究用途（见原文） | 特征识别任务的判分基准 |
| **DeepCAD** <br>[arxiv 2105.09492](https://ar5iv.labs.arxiv.org/html/2105.09492) | 178,238 模型 + 构造序列 | 参数化命令序列（sketch+extrude） | 研究用途 | 序列→CadQuery 编译器的原料；CAD-Steps 即由此重放 |
| **CAD-Steps** <br>[HF](https://huggingface.co/datasets/amzyst1/cad-steps) | DeepCAD 派生 | **逐步构造的中间几何状态**（用 OpenCascade/CadQuery 重放） | 见卡片 | CAD 编辑、历史恢复的中间证据 |
| **CADFS** <br>[CVPR 2026](https://openaccess.thecvf.com/content/CVPR2026/html/Pyatov_CADFS_A_Big_CAD_Program_Dataset_and_Framework_for_Computer-Aided_CVPR_2026_paper.html) | 450k 模型 / 15 类操作 | **FeatureScript 程序** + 多模态标注 | **CC BY 4.0** | 程序化 CAD 的大规模先验；需 FeatureScript→CadQuery 转换 |
| **ABC** | ~1M | 仅 STEP/Parasolid 几何 | MIT（代码）/看数据条款 | 反向工程（需 Level 4 比较，我们还没有） |

### 2.3 关键判断：为什么「外接数据集」现在还不能直接用

三个障碍，按难度排序：

1. **判分格式不匹配**：外部数据给「参考模型 + 文本」，我们要的是「instruction + constraints」。解决办法是**从参考几何派生约束**——用 `cadkit.geometry_inspector` 在参考模型上算出 bbox/volume/solid/holes，再把这些写进 `constraints`。这一步不需要 Hausdorff 比较，v2 就能做；代价是判分比 Level 4 弱（等价类会漏判）。
2. **难度分布未知**：Text2CAD/UniCAD 以 sketch+extrude 为主，很可能被 `deepseek-flash` 一次做对（我们已在自建 30 条上看到 96.7%）。必须过一遍「B0 筛选」，只留 B0 通过率 ∈ [0, 2/3] 的样本。
3. **许可**：CC BY-NC-SA（Text2CAD/Text-to-CadQuery）意味着**非商业 + 相同方式共享**，论文/代码发布要写清楚；CC BY 4.0（UniCAD/CADFS）最友好。Autodesk 与 MFCAD++ 需逐条读许可。

### 2.4 建议：混合数据集

| 集合 | 规模 | 来源 | 目的 |
|---|---|---|---|
| **v2a 合成集** | 50–60 | 自建脚本（新增 shell/revolve/sweep/loft/特征相交/多实体/紧公差族） | 主实验：可控难度、Level 3 判分、可归因 |
| **v2b 外部集** | 50–100 | UniCAD（CC BY）或 Text-to-CadQuery（NC） | 外部有效性：证明经验不是只对我手写题有效 |
| v2c 特征/历史雏形 | 20–30 | CAD-Steps / Fusion Reconstruction | 为第 5 节的后续任务做可行性验证 |

v2a 先做（不需要外部数据、不需要新判分之外的依赖）；v2b 需要先实现「从参考几何派生约束」的转换脚本。

---

## 3. 现在的任务形态：text → CadQuery 程序 → 单实体

准确描述：

```
instruction + units + coordinate_system + constraints + tolerances
        ↓  Generator（LLM）
一个 CadQuery Python 程序（final_answer 字符串）
        ↓  Executor（子进程）
一个 B-Rep 实体 + STEP
        ↓  Validator（确定性）
solid 数 / 有效性 / bbox / volume /（未来）孔位-孔径-壁厚
```

不是「CAD 命令序列生成」（DeepCAD/Text2CAD 那种 sketch+extrude 序列），也不是多模态输入、不是装配、不是编辑。这决定了它与外部数据集的接口：**只要能把外部数据变成「文本 + 一段可执行代码 + 可派生的约束」，就能接进来**。

## 4. Playbook 里的经验是不是「通用 CAD 知识」？

诚实回答：**分三层，只有前两层算可迁移，而且迁移范围目前只验证到 CadQuery 内部。**

| 层 | 内容（真实条目举例） | 迁移范围 | 现状 |
|---|---|---|---|
| L1 内核/API 行为 | `hole()` 默认贯穿；`hole(d)` 与 `circle(d/2).cutThruAll()` 等价；圆柱轴符号可能相反，应按绝对值判平行；切刀要双向拉伸并超出两端 | **任何 CadQuery/OCCT 任务**（换零件也成立） | 已有 5+ 条，`helpful/harmful` 开始累积 |
| L2 特征/选择/验证策略 | 圆柱面数 = 圆角边数 + 通孔数；体积缺口反推切除截面；平面数量区分通槽与盲槽 | **同族或相邻族**（板类零件） | 已有若干条，`applicability` 限制范围 |
| L3 任务特异常数 | 「60×40×10 的体积是 24000」 | 只对单个任务 | 已用 `parametric=false` + `non_parametric_rate` 度量并压制（最近一轮为 0） |

尚未验证的事（不能宣称）：

- **跨族迁移**（fillet 族学到的能不能帮到 hole 族）没有测过；
- **跨内核**（FreeCAD/build123d/NX）没有测过，L1 里很多条目是 CadQuery API 特有的；
- **跨任务形态**（编辑/特征识别/历史恢复）不能自动迁移，见下节。

## 5. 后续任务形态：可行性判断

| 方向 | 与现有架构的关系 | 需要新增什么 | 数据集 | 难度 |
|---|---|---|---|---|
| **CAD 编辑**（给定 STEP + 编辑指令，改一处且别处不变） | 架构 80% 复用：程序生成→执行→验证 | ① 输入参考模型；② **前后对比证据**（体积/面数/拓扑差）；③ 不变量检查（未涉及的区域必须不变）；④ **稳定选择**（拓扑命名，最大难点） | Fusion360 Reconstruction、CAD-Steps | 中 |
| **CAD 特征提取**（从模型识别孔/槽/圆角等） | 动作空间不同（输出标签而非程序） | 逐面/逐特征标签的输出格式 + IoU 判分；Playbook 换成「识别启发式」 | MFCAD++、Fusion Segmentation | 中 |
| **历史恢复**（STEP → 参数化特征树 / PRT） | 输出仍是程序，但**判分完全不同** | Level 4 几何等价比较 + **序列级指标**（特征数/类型/顺序匹配）；程序空间要能表达 GT 历史 | DeepCAD、Fusion Reconstruction、CAD-Steps | 高（研究级） |

三条结论：

1. **当前 Playbook 内容不能直接搬到这三个方向**。能搬的是 L1（内核行为）与部分 L2（选择策略），而特征提取/历史恢复需要的是完全不同的知识与判分。
2. **能搬的是「骨架」**：执行→几何证据→反思→上下文维护这套机制与 `cadkit`、sidecar、指标体系，与具体任务形态无关。这也是论文真正的贡献点。
3. **顺序建议**：编辑 → 特征提取 → 历史恢复。编辑与当前形态最接近（只多一个「输入模型 + 不变量」），历史恢复需要 Level 4 + 序列判分，不宜早做。

---

## 6. 对 Phase 7A 的具体调整

原计划（只做自建 v2）改为：

1. 先做 **Level 3 判分**（holes / through_all / wall_thickness / coaxial / slot_orientation）；
2. 自建 **v2a**（50–60 条，新增 7 个更难的操作族），用 B0 三次筛难度，目标 B0 ≈ 30–50%；
3. 写 **`scripts/import_external_tasks.py`**：把外部数据集（JSON/JSONL + CadQuery 代码）转成我们的任务格式——执行参考程序 → 用 `geometry_inspector` 派生 constraints → 写 JSONL → 过 B0 筛选；
4. 用 UniCAD（优先，CC BY 4.0）或 Text-to-CadQuery 抽 50–100 条做 **v2b 外部集**，只用于「外部有效性」表，不参与主要消融；
5. 许可合规：v2b 派生数据按原许可标注，仓库里写清楚来源与限制（NC-SA 不能混进商业发布）。

这一步的目标不是「数据更多」，而是让 B0 掉到 30–50%、让判分能看见孔位/壁厚/通盲错误——否则 B0–B4 之间的差异会被 96.7% 的天花板吃掉。
