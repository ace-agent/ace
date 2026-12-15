# ACE4CAD: B0-B4 on 28 calibrated hard tasks (clean adaptation set; B0/B1/B2 from the no-adaptation reference runs)

Groups: B0, B1, B2, B3, B4 | repeats per group: B0 x3, B1 x3, B2 x3, B3 x2, B4 x2 | tasks: 28

| group | constraint satisfaction | execution success | valid shape | playbook entries | LLM calls | prompt tok | completion tok |
|---|---|---|---|---|---|---|---|
| B0 | 0.690 ± 0.149 | 0.714 ± 0.124 | 0.726 ± 0.144 | 0 | 84 | 141255 | 779964 |
| B1 | 0.667 ± 0.041 | 0.738 ± 0.055 | 0.738 ± 0.055 | 9 | 84 | 187371 | 831275 |
| B2 | 0.595 ± 0.197 | 0.655 ± 0.209 | 0.655 ± 0.209 | 5 | 84 | 199131 | 759242 |
| B3 | 0.768 ± 0.126 | 0.839 ± 0.177 | 0.839 ± 0.177 | 33 | 56 | 395954 | 317364 |
| B4 | 0.911 ± 0.076 | 0.946 ± 0.025 | 0.946 ± 0.025 | 33 | 56 | 391754 | 289706 |

## Per-task outcomes

| task | family | B0 | B1 | B2 | B3 | B4 |
|---|---|---|---|---|---|---|
| g3-hard_housing-0001 | hard_housing | ... | .PP | P.P | PP. | P.. |
| g3-hard_housing-0005 | hard_housing | PPP | P.P | P.P | PP. | PP. |
| g3-hard_housing-0009 | hard_housing | PPP | PPP | .PP | .P. | PP. |
| g3-hard_housing-0020 | hard_housing | PPP | P.P | PP. | PP. | PP. |
| g3-hard_housing-0025 | hard_housing | .PP | PP. | P.P | PP. | PP. |
| g3-hard_housing-0031 | hard_housing | ..P | PP. | ..P | PP. | PP. |
| g3-hard_housing-0034 | hard_housing | PP. | .PP | PP. | ... | PP. |
| g3-hard_housing-0038 | hard_housing | ... | .PP | ... | PP. | .P. |
| g3-hard_plate-0004 | hard_plate | ..P | PP. | ..P | P.. | PP. |
| g3-hard_plate-0015 | hard_plate | P.. | ..P | PPP | P.. | P.. |
| g3-hard_plate-0017 | hard_plate | PPP | P.P | ..P | P.. | PP. |
| g3-hard_plate-0024 | hard_plate | P.P | P.P | PPP | PP. | PP. |
| g3-hard_plate-0030 | hard_plate | .PP | PPP | .PP | P.. | PP. |
| gen-hard_housing-0000 | hard_housing | PPP | P.P | P.P | P.. | PP. |
| gen-hard_housing-0002 | hard_housing | PPP | P.P | ..P | PP. | PP. |
| gen-hard_housing-0009 | hard_housing | .PP | PPP | ..P | PP. | P.. |
| gen-hard_housing-0015 | hard_housing | PPP | PPP | .PP | PP. | PP. |
| gen-hard_housing-0025 | hard_housing | .PP | PP. | P.P | P.. | PP. |
| gen-hard_housing-0035 | hard_housing | P.P | .P. | PPP | PP. | PP. |
| gen-hard_housing-0039 | hard_housing | P.P | P.P | P.P | PP. | P.. |
| gen-hard_housing-0045 | hard_housing | .PP | PP. | PPP | P.. | PP. |
| gen-hard_plate-0004 | hard_plate | PPP | .PP | .P. | .P. | PP. |
| gen-hard_plate-0006 | hard_plate | P.P | .PP | ..P | PP. | PP. |
| gen-hard_plate-0018 | hard_plate | P.P | P.. | .PP | PP. | PP. |
| gen-hard_plate-0028 | hard_plate | P.P | PP. | ..P | .P. | PP. |
| gen-hard_plate-0034 | hard_plate | .PP | PP. | P.P | PP. | PP. |
| gen-hard_plate-0046 | hard_plate | P.P | PPP | .PP | P.. | PP. |
| gen-hard_plate-0049 | hard_plate | PPP | ... | PP. | PP. | PP. |

`P` = constraint-satisfaction pass; one column per repeat.

## Per-family pass rate (pooled over the group's repeats)

| family | B0 | B1 | B2 | B3 | B4 |
|---|---|---|---|---|---|
| hard_housing | 33/48 | 34/48 | 29/48 | 26/32 | 28/32 |
| hard_plate | 25/36 | 22/36 | 21/36 | 17/24 | 23/24 |

## Pairwise comparisons (task x repeat observations)

| comparison | fixed | broken | one-sided sign-test p |
|---|---|---|---|
| B0 → B1 | 20 | 22 | 0.67802 |
| B0 → B2 | 12 | 20 | 0.94491 |
| B0 → B3 | 19 | 10 | 0.06802 |
| B0 → B4 | 18 | 1 | 0.00004 |
| B1 → B2 | 19 | 25 | 0.85439 |
| B1 → B3 | 13 | 8 | 0.19166 |
| B1 → B4 | 15 | 2 | 0.00117 |
| B2 → B3 | 22 | 6 | 0.00186 |
| B2 → B4 | 25 | 1 | 0.00000 |
| B3 → B4 | 12 | 4 | 0.03841 |

> Observations are task × repeat and therefore not independent; treat the p-values as descriptive, not confirmatory.
