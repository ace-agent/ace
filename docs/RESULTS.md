# ACE4CAD: B0-B4 on 28 calibrated hard tasks (2 repeats, 16k budget)

Groups: B0, B1, B2, B3, B4 | repeats: 2 | tasks: 28

| group | constraint satisfaction | execution success | valid shape | playbook entries | LLM calls | prompt tok | completion tok |
|---|---|---|---|---|---|---|---|
| B0 | 0.607 ± 0.051 | 0.643 ± 0.000 | 0.643 ± 0.000 | 0 | 56 | 94170 | 546345 |
| B1 | 0.679 ± 0.051 | 0.768 ± 0.025 | 0.768 ± 0.025 | 9 | 56 | 124914 | 504011 |
| B2 | 0.482 ± 0.025 | 0.536 ± 0.051 | 0.536 ± 0.051 | 5 | 56 | 132754 | 502551 |
| B3 | 0.679 ± 0.152 | 0.804 ± 0.177 | 0.804 ± 0.177 | 24 | 56 | 301790 | 393279 |
| B4 | 0.946 ± 0.025 | 0.964 ± 0.000 | 0.964 ± 0.000 | 21 | 56 | 274658 | 311798 |

## Per-task outcomes

| task | family | B0 | B1 | B2 | B3 | B4 |
|---|---|---|---|---|---|---|
| g3-hard_housing-0001 | hard_housing | .. | .P | P. | P. | PP |
| g3-hard_housing-0005 | hard_housing | PP | P. | P. | .. | PP |
| g3-hard_housing-0009 | hard_housing | PP | PP | .P | PP | PP |
| g3-hard_housing-0020 | hard_housing | PP | P. | PP | PP | PP |
| g3-hard_housing-0025 | hard_housing | .P | PP | P. | P. | PP |
| g3-hard_housing-0031 | hard_housing | .. | PP | .. | .. | P. |
| g3-hard_housing-0034 | hard_housing | PP | .P | PP | P. | PP |
| g3-hard_housing-0038 | hard_housing | .. | .P | .. | PP | PP |
| g3-hard_plate-0004 | hard_plate | .. | PP | .. | PP | P. |
| g3-hard_plate-0015 | hard_plate | P. | .. | PP | PP | PP |
| g3-hard_plate-0017 | hard_plate | PP | P. | .. | P. | PP |
| g3-hard_plate-0024 | hard_plate | P. | P. | PP | .P | PP |
| g3-hard_plate-0030 | hard_plate | .P | PP | .P | PP | PP |
| gen-hard_housing-0000 | hard_housing | PP | P. | P. | .. | PP |
| gen-hard_housing-0002 | hard_housing | PP | P. | .. | PP | PP |
| gen-hard_housing-0009 | hard_housing | .P | PP | .. | PP | .P |
| gen-hard_housing-0015 | hard_housing | PP | PP | .P | PP | PP |
| gen-hard_housing-0025 | hard_housing | .P | PP | P. | P. | PP |
| gen-hard_housing-0035 | hard_housing | P. | .P | PP | PP | PP |
| gen-hard_housing-0039 | hard_housing | P. | P. | P. | PP | PP |
| gen-hard_housing-0045 | hard_housing | .P | PP | PP | PP | PP |
| gen-hard_plate-0004 | hard_plate | PP | .P | .P | PP | PP |
| gen-hard_plate-0006 | hard_plate | P. | .P | .. | P. | PP |
| gen-hard_plate-0018 | hard_plate | P. | P. | .P | P. | PP |
| gen-hard_plate-0028 | hard_plate | P. | PP | .. | PP | PP |
| gen-hard_plate-0034 | hard_plate | .P | PP | P. | P. | PP |
| gen-hard_plate-0046 | hard_plate | P. | PP | .P | .. | PP |
| gen-hard_plate-0049 | hard_plate | PP | .. | PP | .P | PP |

`P` = constraint-satisfaction pass; one column per repeat.

## Per-family pass rate (pooled over repeats)

| family | B0 | B1 | B2 | B3 | B4 |
|---|---|---|---|---|---|
| hard_housing | 20/32 | 23/32 | 16/32 | 22/32 | 30/32 |
| hard_plate | 14/24 | 15/24 | 11/24 | 16/24 | 23/24 |

## Pairwise comparisons (task x repeat observations)

| comparison | fixed | broken | one-sided sign-test p |
|---|---|---|---|
| B0 → B1 | 16 | 12 | 0.28579 |
| B0 → B2 | 10 | 17 | 0.93896 |
| B0 → B3 | 16 | 12 | 0.28579 |
| B0 → B4 | 19 | 0 | 0.00000 |
| B1 → B2 | 10 | 21 | 0.98528 |
| B1 → B3 | 13 | 13 | 0.57749 |
| B1 → B4 | 18 | 3 | 0.00074 |
| B2 → B3 | 18 | 7 | 0.02164 |
| B2 → B4 | 26 | 0 | 0.00000 |
| B3 → B4 | 17 | 2 | 0.00036 |

> Observations are task × repeat and therefore not independent; treat the p-values as descriptive, not confirmatory.
