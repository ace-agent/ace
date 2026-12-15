# Ablations on the 28-task calibrated set (16k budget)

| group | description | repeats | constraint satisfaction | hard_housing | hard_plate |
|---|---|---|---|---|---|
| B0 | no memory | 3 | 0.690 | 33/48 | 25/36 |
| B3 | text-only reflection | 2 | 0.768 | 26/32 | 17/24 |
| B4 | full method (evidence + CAD playbook + curation) | 2 | 0.911 | 28/32 | 23/24 |
| A2 | B4 without applicability metadata | 2 | 0.857 | 28/32 | 20/24 |
| A3 | B4 without dedup/promotion/retirement/pruning | 2 | 0.929 | 28/32 | 24/24 |

## Pairwise comparisons

| comparison | fixed | broken | one-sided sign-test p |
|---|---|---|---|
| B4 vs A2 (favours B4) | 8 | 5 | 0.2905 |
| B4 vs A3 (favours B4) | 4 | 5 | 0.7461 |
| A2 vs A3 (favours A2) | 3 | 7 | 0.9453 |
| B4 vs B3 (favours B4) | 12 | 4 | 0.0384 |
| B4 vs B0 (favours B4) | 18 | 1 | 0.0000 |

Observations are task x repeat and therefore not independent; p-values are descriptive.
