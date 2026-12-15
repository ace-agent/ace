# Ablations on the 28-task calibrated set (16k budget)

| group | description | repeats | constraint satisfaction | hard_housing | hard_plate |
|---|---|---|---|---|---|
| B0 | no memory | 3 | 0.690 | 33/48 | 25/36 |
| B3 | text-only reflection | 3 | 0.750 | 36/48 | 27/36 |
| B4 | full method (evidence + CAD playbook + curation) | 3 | 0.905 | 44/48 | 32/36 |
| A2 | B4 without applicability metadata | 3 | 0.857 | 40/48 | 32/36 |
| A3 | B4 without dedup/promotion/retirement/pruning | 3 | 0.881 | 44/48 | 30/36 |

## Pairwise comparisons

| comparison | fixed | broken | one-sided sign-test p |
|---|---|---|---|
| B4 vs A2 (favours B4) | 11 | 7 | 0.2403 |
| B4 vs A3 (favours B4) | 9 | 7 | 0.4018 |
| A2 vs A3 (favours A2) | 8 | 10 | 0.7597 |
| B4 vs B3 (favours B4) | 20 | 7 | 0.0096 |
| B4 vs B0 (favours B4) | 23 | 5 | 0.0005 |

Observations are task x repeat and therefore not independent; p-values are descriptive.
