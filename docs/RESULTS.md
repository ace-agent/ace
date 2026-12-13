# ACE4CAD: B0/B3/B4 on 28 calibrated hard tasks (2 repeats)

Groups: B0, B3, B4 | repeats: 2 | tasks: 28

| group | constraint satisfaction | execution success | valid shape | playbook entries | LLM calls | prompt tok | completion tok |
|---|---|---|---|---|---|---|---|
| B0 | 0.607 ± 0.051 | 0.643 ± 0.000 | 0.643 ± 0.000 | 0 | 56 | 94170 | 546345 |
| B3 | 0.679 ± 0.152 | 0.804 ± 0.177 | 0.804 ± 0.177 | 24 | 56 | 301790 | 393279 |
| B4 | 0.946 ± 0.025 | 0.964 ± 0.000 | 0.964 ± 0.000 | 21 | 56 | 274658 | 311798 |

## Per-task outcomes

| task | family | B0 | B3 | B4 |
|---|---|---|---|---|
| g3-hard_housing-0001 | hard_housing | .. | P. | PP |
| g3-hard_housing-0005 | hard_housing | PP | .. | PP |
| g3-hard_housing-0009 | hard_housing | PP | PP | PP |
| g3-hard_housing-0020 | hard_housing | PP | PP | PP |
| g3-hard_housing-0025 | hard_housing | .P | P. | PP |
| g3-hard_housing-0031 | hard_housing | .. | .. | P. |
| g3-hard_housing-0034 | hard_housing | PP | P. | PP |
| g3-hard_housing-0038 | hard_housing | .. | PP | PP |
| g3-hard_plate-0004 | hard_plate | .. | PP | P. |
| g3-hard_plate-0015 | hard_plate | P. | PP | PP |
| g3-hard_plate-0017 | hard_plate | PP | P. | PP |
| g3-hard_plate-0024 | hard_plate | P. | .P | PP |
| g3-hard_plate-0030 | hard_plate | .P | PP | PP |
| gen-hard_housing-0000 | hard_housing | PP | .. | PP |
| gen-hard_housing-0002 | hard_housing | PP | PP | PP |
| gen-hard_housing-0009 | hard_housing | .P | PP | .P |
| gen-hard_housing-0015 | hard_housing | PP | PP | PP |
| gen-hard_housing-0025 | hard_housing | .P | P. | PP |
| gen-hard_housing-0035 | hard_housing | P. | PP | PP |
| gen-hard_housing-0039 | hard_housing | P. | PP | PP |
| gen-hard_housing-0045 | hard_housing | .P | PP | PP |
| gen-hard_plate-0004 | hard_plate | PP | PP | PP |
| gen-hard_plate-0006 | hard_plate | P. | P. | PP |
| gen-hard_plate-0018 | hard_plate | P. | P. | PP |
| gen-hard_plate-0028 | hard_plate | P. | PP | PP |
| gen-hard_plate-0034 | hard_plate | .P | P. | PP |
| gen-hard_plate-0046 | hard_plate | P. | .. | PP |
| gen-hard_plate-0049 | hard_plate | PP | .P | PP |

`P` = constraint-satisfaction pass; one column per repeat.

## Per-family pass rate (pooled over repeats)

| family | B0 | B3 | B4 |
|---|---|---|---|
| hard_housing | 20/32 | 22/32 | 30/32 |
| hard_plate | 14/24 | 16/24 | 23/24 |

## Pairwise comparisons (task x repeat observations)

| comparison | fixed | broken | one-sided sign-test p |
|---|---|---|---|
| B0 → B3 | 16 | 12 | 0.28579 |
| B0 → B4 | 19 | 0 | 0.00000 |
| B3 → B4 | 17 | 2 | 0.00036 |

> Observations are task × repeat and therefore not independent; treat the p-values as descriptive, not confirmatory.
