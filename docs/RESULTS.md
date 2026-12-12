# Pre-experiment (hard tasks, 2 repeats)

Groups: B0, B3, B4 | repeats: 2 | tasks: 15

| group | constraint satisfaction | execution success | valid shape | playbook entries | LLM calls | prompt tok | completion tok |
|---|---|---|---|---|---|---|---|
| B0 | 0.633 ± 0.141 | 0.667 ± 0.094 | 0.667 ± 0.094 | 0 | 30 | 50404 | 268095 |
| B3 | 0.833 ± 0.141 | 0.900 ± 0.141 | 0.900 ± 0.141 | 19 | 30 | 128089 | 199401 |
| B4 | 0.967 ± 0.047 | 1.000 ± 0.000 | 1.000 ± 0.000 | 22 | 30 | 144094 | 160254 |

## Per-task outcomes

| task | family | B0 | B3 | B4 |
|---|---|---|---|---|
| gen-hard_housing-0000 | hard_housing | .P | PP | PP |
| gen-hard_housing-0002 | hard_housing | PP | PP | PP |
| gen-hard_housing-0009 | hard_housing | .P | PP | PP |
| gen-hard_housing-0015 | hard_housing | PP | PP | PP |
| gen-hard_housing-0025 | hard_housing | P. | PP | PP |
| gen-hard_housing-0035 | hard_housing | .P | PP | PP |
| gen-hard_housing-0039 | hard_housing | P. | PP | PP |
| gen-hard_housing-0045 | hard_housing | PP | PP | PP |
| gen-hard_plate-0004 | hard_plate | .. | .P | PP |
| gen-hard_plate-0006 | hard_plate | .P | PP | PP |
| gen-hard_plate-0018 | hard_plate | .P | PP | PP |
| gen-hard_plate-0028 | hard_plate | .. | .P | P. |
| gen-hard_plate-0034 | hard_plate | PP | .P | PP |
| gen-hard_plate-0046 | hard_plate | PP | .. | PP |
| gen-hard_plate-0049 | hard_plate | PP | PP | PP |

`P` = constraint-satisfaction pass; one column per repeat.

## Per-family pass rate (pooled over repeats)

| family | B0 | B3 | B4 |
|---|---|---|---|
| hard_housing | 11/16 | 16/16 | 16/16 |
| hard_plate | 8/14 | 9/14 | 13/14 |

## Pairwise comparisons (task x repeat observations)

| comparison | fixed | broken | one-sided sign-test p |
|---|---|---|---|
| B0 → B3 | 9 | 3 | 0.07300 |
| B0 → B4 | 10 | 0 | 0.00098 |
| B3 → B4 | 5 | 1 | 0.10938 |

> Observations are task × repeat and therefore not independent; treat the p-values as descriptive, not confirmatory.
