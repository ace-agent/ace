# Cross-family transfer (旧结果：适应集与测试集有重叠，待 xfam2 干净重跑替代)

> 2026-12-16：以下结果使用旧适应集（与测试集重叠 3–4 条），不可引用；
> 干净重跑在 `results/xfam2_*` 进行中。

Adaptation uses 10 tasks from one family; evaluation uses the curated tasks of the other family.

| direction | test family | B0 baseline | B4 cross-family | B4 same-family (reference) |
|---|---|---|---|---|
| plate -> housing | hard_housing | 0.688 | 0.875 (7/8) | 1.000 |
| housing -> plate | hard_plate | 0.571 | 0.857 (6/7) | 0.929 |

B0 baselines are pooled over the two repeats of the main experiment (same tasks).
Cross-family runs are single-repeat.
