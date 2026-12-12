# Cross-family transfer

Adaptation uses 10 tasks from one family; evaluation uses the curated tasks of the other family.

| direction | test family | B0 baseline | B4 cross-family | B4 same-family (reference) |
|---|---|---|---|---|
| plate -> housing | hard_housing | 0.688 | 0.875 (7/8) | 1.000 |
| housing -> plate | hard_plate | 0.571 | 0.857 (6/7) | 0.929 |

B0 baselines are pooled over the two repeats of the main experiment (same tasks).
Cross-family runs are single-repeat.
