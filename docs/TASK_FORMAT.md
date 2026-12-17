# ACE4CAD 数据集位置、任务格式与提交范式

_最后更新：2026-12-17_

这份文档说明当前实验用的适应集/测试集放在哪里、任务记录是什么格式，以及你新找到的数据应该怎样放置、按什么范式整理，方便我后续导入、筛选和做实验。

---

## 1. 当前数据放在哪里

### 1.1 在用数据（当前干净结果）

| 用途 | 文件（相对仓库根 `D:\ace4cad`） | 条数 | 是否被 git 忽略 |
|---|---|---|---|
| **测试集**（28 条校准测试集） | `data/curated/hard_test30.jsonl` | 28 | 是（`data/curated/` 整体忽略） |
| 测试集配置 | `data/curated/hard30_config.json`（数据集键名 `curated_hard30`） | — | 是 |
| **适应集 train** | `data/curated/hard_adapt20_train.jsonl` | 20 | 是 |
| 适应集 val | `data/curated/hard_adapt20_val.jsonl` | 9 | 是 |
| 适应集配置 | `data/curated/hard_adapt20_config.json`（键名 `hard_adapt`） | — | 是 |
| 跨族实验数据 | `data/curated/xfam2_*.jsonl` + 对应 `*_config.json` | — | 是 |
| 仓库内置种子任务 | `eval/cad/data/cad_seed_{train,val,test}.jsonl` + `eval/cad/data/cad_config.json` | 18 / 9 / 9 | 否（随仓库提交） |
| 外部（Text-to-CadQuery）导入后 | `eval/cad/data/external_t2cq_120.jsonl` + `eval/cad/data/external_config.json` | 120 | jsonl 是；config 不是 |
| 外部原始配对文件 | `data/external/*.jsonl`（如 `t2cq_test_head.jsonl`、`external_single_solid.jsonl`） | — | 是（`data/external/` 整体忽略） |

> 说明：文件名里的 “30/20” 是生成时的候选数量，经过校准/筛选后实际为测试集 28 条、适应集 train 20 条；请以文件实际行数为准。
>
> 旧的中等难度/饱和数据（`data/curated/medium_test.jsonl`、`hard_test.jsonl`、`generated_*.jsonl` 等）仍在，但当前干净结果只使用上面表格中的 `hard_test30` / `hard_adapt20` / `xfam2_*`。

### 1.2 不是数据、不要放新数据的地方

- `results/`：实验运行产物（`clean_main`、`experiment_clean20`、`clean_ablations`、`xfam2_*`），**只读**；新案例数据不要放这里。
- `app/state/`：Web 应用的 Playbook、历史记录、LLM 日志、缓存；与实验数据集无关。
- `docs/`：文档与模板（可以放说明，不放新数据）。

### 1.3 新数据建议放哪里

| 你手上的数据形态 | 放到哪里 | 备注 |
|---|---|---|
| **原始配对**：自然语言描述 + CadQuery 参考代码 | `data/external/<你的数据集名>/raw.jsonl`（也可直接放 `data/external/` 下） | 最省事，我可以用 `scripts/import_external_tasks.py` 转换：执行参考程序 → 测几何 → 自动派生 constraints |
| **已经是任务格式**（含 `constraints`） | `data/external/<名字>/tasks.jsonl`，并在同目录放 `config.json` | 我只需要校验并接入；也可以直接放 `data/curated/new_<名字>.jsonl` |
| **只有参考 STEP 几何**（没有代码/文本约束） | `data/external/<名字>/step/*.step` + 一个 `manifest.jsonl`（列出 task_id、instruction、step 文件名） | 目前没有现成导入器；你放好后告诉我，我写一个从 STEP 测几何、派生 constraints 的导入脚本 |
| **只有文本 + 测试/约束**（例如 CADTestBench 风格） | `data/external/<名字>/` 原样放好 + 简短 README 说明字段 | 需要额外映射测试到 constraints，我可以一起做 |

> `data/external/` 和 `data/curated/` 都已被 `.gitignore` 忽略，所以放进去的文件不会被提交；这是有意为之（外部数据多数是 CC BY-NC-SA 等非商业许可）。请在目录里留一个简短的 `SOURCE.md`（数据集名称、链接、许可证、下载日期），并把许可证写进每条记录的 `metadata.license`。

---

## 2. 任务记录格式（JSONL）

每个数据集文件是 **JSON Lines**：UTF-8 编码，**一行一个 JSON 对象**（不要写成跨行的 pretty JSON，也不要包成数组）。空行会被忽略。

### 2.1 顶层字段

只允许下面 9 个顶层字段（`CadTask.from_dict` 会拒绝未知字段）：

| 字段 | 必填 | 类型 / 默认 | 说明 |
|---|---|---|---|
| `task_id` | 是 | 非空字符串 | 唯一；建议 `new-<数据集>-0001` 这样带前缀，避免和现有 `gen-*`、`ext-*` 冲突 |
| `instruction` | 是 | 非空字符串 | 自然语言描述（建议英文，与现有任务和模型一致）；应自包含、提到关键尺寸 |
| `units` | 否 | `"mm"`（默认）；可选 `mm/cm/m/in` | **数值的单位**。`constraints` 里的 bbox/体积/孔径、以及参考几何的坐标都用这个单位；我们的测试集主要是 mm。Text-to-CadQuery 的原始数据很多是 m，导入时用 `--units m` |
| `coordinate_system` | 否 | 对象，默认 `{}` | 例如 `{"origin": "part_centre", "axes": {"x": "length", "y": "width", "z": "height"}}`；会放进给模型的 prompt |
| `constraints` | 否 | 对象，默认 `{}` | 判分规格，见 §2.2。为空时只检查 `require_non_null` + `require_valid_shape`（等于只检查有效几何） |
| `tolerances` | 否 | 对象，默认 `{}` | 常用 `{"length": 0.01, "volume_rel": 0.001}`；`length` 作为 bbox 的默认容差，`volume_rel` 作为体积的默认相对容差 |
| `reference_model` | 否 | `null` 或字符串 | 目前判分不使用，保持 `null` 即可 |
| `output_format` | 否 | `"step"`（默认）或 `"none"` | 生成目标格式，保持 `"step"` |
| `metadata` | 否 | 对象，默认 `{}` | 自由附加信息。**以下划线开头的键（如 `_note`）不会进入给模型的 prompt** |

`metadata` 里建议放：`family`（族名，用于分组/过滤/实验案例页的 GT 重建）、`difficulty`、`source`、`license`、`split`（`train`/`val`/`test`）、`tags`、`instruction_style`。程序生成的任务还带 `generator_params`、`generator_seed`（**只有程序生成的任务才有**；实验案例页依赖 `family + generator_params` 重建 Ground Truth 参考程序/几何，外部导入的新数据不会有这个字段，页面会显示 GT 参考程序不可用但约束仍显示）。

### 2.2 `constraints` 支持哪些检查

| 约束键 | 结构 | 含义 / 默认容差 |
|---|---|---|
| `require_non_null` | `true` | 形状非空（默认 true） |
| `require_valid_shape` | `true` | `BRepCheck_Analyzer` 通过（默认 true） |
| `expected_solid_count` | `1` | 精确的实体数量 |
| `bbox_size` | `{"x": 130.0, "y": 70.0, "z": 22.0}`（可加 `"tolerance"`） | 包围盒三边；默认容差 = `tolerances.length` |
| `volume` | `{"target": 180079.84}`（可加 `"rel_tolerance"`） | 体积；默认相对容差 = `tolerances.volume_rel`（若没给则 1e-3） |
| `area` | `{"target": 29591.73}`（可加 `"rel_tolerance"`） | 表面积；默认相对容差 1e-5（构造无关，用作形状守卫） |
| `holes` | 见下方 | 孔（数量、直径、位置、通/盲），孔按圆柱轴线合并后比较 |
| `through_all` | `true` | 所有孔都是通孔（可单独使用） |
| `wall_thickness` | `{"target": 2.0}`（可加 `"tolerance"`） | 壁厚（`min_opposing_plane_distance` 的近似：相对平行平面的最小距离；只对有意义的薄壁/壳体零件用） |
| `topology` | `{"cylinders": 12}`（可加整数 `"tolerance"`，默认 0） | 圆柱轴线数量（构造无关）。也可写 `faces`/`edges`/`vertices` 但它们是特定构造法的计数，不推荐 |

`holes` 有两种写法：

```json
"holes": {"count": 4, "diameter": 5.0,
          "positions": [[-45.0, -25.0], [-45.0, 25.0], [45.0, -25.0], [45.0, 25.0]],
          "through": true, "tolerance": 0.05}
```

或按直径分组：

```json
"holes": {
  "groups": [
    {"count": 4, "diameter": 5.0, "positions": [...], "through": true},
    {"count": 4, "diameter": 8.0, "positions": [...], "through": false}
  ],
  "tolerance": 0.05
}
```

- `positions`：每个孔轴线位置，`[x, y]` 或 `[x, y, z]` 数值（现有任务主要是 2D `[x, y]`；外部导入数据多为 3D）。
- `tolerance`：位置匹配容差，默认 0.1；`diameter_tolerance`：直径容差，默认 0.05；可写在 `holes` 顶层。
- `through`：`true` 通孔 / `false` 盲孔；省略则不检查通盲。

> ⚠️ 判分器会**静默忽略**不认识的 constraint 键；拼错一个键名（例如 `bbox` 写成 `bbox_size` 以外的词）会让对应检查消失。用 §4 的校验脚本可以收到未知键的警告。
>
> 手写 `constraints` 时，所有数值必须来自**参考几何的实测**（参考程序执行后的 `bbox`/体积/面积/孔/轴线数），不要凭描述估算。最稳妥的方式是：你只提供 `instruction + reference_program`（或 STEP），让我用 `cadkit.features.derive_constraints_from_report` 自动派生。

### 2.3 完整示例（真实可用的任务记录）

`docs/templates/task_example.jsonl` 是下面这条记录的单行 JSONL（来自我们的 `hard_housing` 任务，仅改了 `task_id`）。为了可读，下面用缩进展示；**实际文件必须写回单行 JSON**：

```json
{
  "task_id": "my-newtask-0001",
  "instruction": "Create a 130 x 70 x 22 mm block centred at the origin, cut a centred pocket 65 mm by 35 mm and 8 mm deep into the top face, drill four 5 mm through holes at (+-45, +-25) mm, then fillet the four vertical edges with radius 4 mm.",
  "units": "mm",
  "coordinate_system": {"origin": "part_centre", "axes": {"x": "length", "y": "width", "z": "height"}},
  "constraints": {
    "expected_solid_count": 1,
    "bbox_size": {"x": 130.0, "y": 70.0, "z": 22.0},
    "volume": {"target": 180079.840795},
    "area": {"target": 29591.734337, "rel_tolerance": 1e-05},
    "holes": {
      "groups": [
        {"count": 4, "diameter": 5.0, "positions": [[-45.0,-25.0],[-45.0,25.0],[45.0,-25.0],[45.0,25.0]], "through": true},
        {"count": 4, "diameter": 8.0, "positions": [[-28.5,-13.5],[-28.5,13.5],[28.5,-13.5],[28.5,13.5]], "through": false}
      ],
      "tolerance": 0.05
    },
    "topology": {"cylinders": 12}
  },
  "tolerances": {"length": 0.01, "volume_rel": 0.001},
  "output_format": "step",
  "reference_model": null,
  "metadata": {
    "family": "hard_housing", "difficulty": "hard", "source": "programmatic_generator",
    "license": "CC0-1.0", "split": "test", "tags": ["hard_housing", "standard"],
    "ground_truth_method": "reference program executed and measured; constraints derived by cadkit.features"
  }
}
```

模板文件里的原始记录还带有 `generator_params` / `generator_seed` / `b0_*` 等元数据，那些是程序生成任务的附加信息，你的新数据**不需要**这些字段。

### 2.4 原始配对格式（推荐你直接使用的那种）

如果你找到的是“自然语言描述 + CadQuery 参考代码”的原始数据（Text-to-CadQuery、Text2CAD 转 CadQuery、CAD-Recode、Zero-To-CAD 等），**不需要自己手写 constraints**，直接保存成：

```json
{"input": "Create a 40 x 30 x 8 mm block centred at the origin.", "output": "import cadquery as cq\n\nresult = cq.Workplane(\"XY\").box(40.0, 30.0, 8.0)\n"}
```

- 一行一条，UTF-8。`input` 也可写 `description` / `text` / `instruction`；`output` 也可写 `code` / `program` / `cadquery`。
- 文件示例：`docs/templates/raw_pair_example.jsonl`。
- 我运行 `scripts/import_external_tasks.py --input ... --out ... --units <mm 或 m> --license <...> --source <...>` 后，它会：在沙箱执行参考程序 → 检查有效几何 → 用 `cadkit.features` 从参考几何派生 constraints（bbox、volume、holes、through_all、area、topology 等）→ 写入任务格式 JSONL；执行失败或非单实体的记录会被丢弃并在报告里计数。
- 注意单位：原始数据若按米（如 Text2CAD/Text-to-CadQuery 的归一化模型，约 0.1 m 量级）测量，用 `--units m`；如果是常规 mm 尺寸，用 `--units mm`。

### 2.5 配置 JSON（把数据集挂给实验用）

```json
{
  "my_new_data": {
    "train_data": "data/external/my_new_data/train.jsonl",
    "val_data": "data/external/my_new_data/val.jsonl",
    "test_data": "data/external/my_new_data/test.jsonl"
  }
}
```

- 键名（这里是 `my_new_data`）是数据集名；路径相对仓库根目录（`D:\ace4cad`）或绝对路径。
- 适应需要 `train_data`（+ 常用 `val_data`）；纯测试只需 `test_data`。
- 适应集与测试集务必来自不同族/不同任务，不能重叠（我会再跑重叠断言）。
- 现有例子：`data/curated/hard30_config.json`、`data/curated/hard_adapt20_config.json`、`eval/cad/data/external_config.json`。

---

## 3. 你的新数据可以怎么交给我

最推荐的两种方式：

1. **原始配对**（省事）：`data/external/<数据集名>/raw.jsonl` + 一个 `SOURCE.md`（链接、许可、下载日期、单位是 mm 还是 m）。我会先跑 `import_external_tasks.py` 并做筛选。
2. **任务格式**：`data/external/<数据集名>/tasks.jsonl` + `config.json` + `SOURCE.md`。请先用下面命令校验。

如果只有 STEP、CADTestBench 测试文件或其它格式，放在 `data/external/<数据集名>/` 并写 `SOURCE.md` 描述结构，告诉我就行。

**不要**做：不要把新数据提交 git（`data/external/`、`data/curated/` 已忽略）；不要放进 `results/`；不一定需要全部下载——可以先放 20–50 条样例，我做一个低成本探针后再决定是否扩大。

---

## 4. 校验命令

写好/放好任务格式文件后，在仓库根运行：

```powershell
cd D:\ace4cad
& C:\ProgramData\anaconda3\envs\cad_agent\python.exe scripts\validate_task_file.py `
    data\external\my_new_data\tasks.jsonl `
    --config data\external\my_new_data\config.json
```

脚本检查：JSON 可解析、`CadTask` 必填字段/允许字段/单位与输出格式、`task_id` 是否重复、`instruction` 非空、已知 constraint 键的结构（未知键会警告）、config 里的数据路径是否存在。通过时最后打印 `OK`（退出码 0），有错误打印 `FAILED`（退出码 1）。

模板自检（应通过）：

```powershell
& C:\ProgramData\anaconda3\envs\cad_agent\python.exe scripts\validate_task_file.py docs\templates\task_example.jsonl
```

---

## 5. 附：相关文件

- 任务 schema 与字段校验：`cadkit/task_schema.py`
- 判分/约束实现：`cadkit/validator.py`（`validate`）
- 从参考几何派生约束：`cadkit/features.py`（`derive_constraints_from_report`）
- 外部配对导入：`scripts/import_external_tasks.py`
- 任务校验：`scripts/validate_task_file.py`
- 模板：`docs/templates/task_example.jsonl`、`docs/templates/raw_pair_example.jsonl`
- 数据总览与生成流程：`docs/DATA_PIPELINE.md`、`docs/DATASET_STRATEGY.md`
