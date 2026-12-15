# ACE4CAD: B0-B4 on 28 calibrated hard tasks (3 repeats, 16k budget)

Groups: B0, B1, B2, B3, B4 | repeats: 3 | tasks: 28

| group | constraint satisfaction | execution success | valid shape | playbook entries | LLM calls | prompt tok | completion tok |
|---|---|---|---|---|---|---|---|
| B0 | 0.690 ± 0.149 | 0.714 ± 0.124 | 0.726 ± 0.144 | 0 | 84 | 141255 | 779964 |
| B1 | 0.667 ± 0.041 | 0.738 ± 0.055 | 0.738 ± 0.055 | 9 | 84 | 187371 | 831275 |
| B2 | 0.595 ± 0.197 | 0.655 ± 0.209 | 0.655 ± 0.209 | 5 | 84 | 199131 | 759242 |
| B3 | 0.750 ± 0.164 | 0.869 ± 0.169 | 0.869 ± 0.169 | 22 | 84 | 432763 | 515349 |
| B4 | 0.905 ± 0.074 | 0.964 ± 0.000 | 0.964 ± 0.000 | 20 | 84 | 410279 | 421794 |

## Per-task outcomes

| task | family | B0 | B1 | B2 | B3 | B4 |
|---|---|---|---|---|---|---|
| g3-hard_housing-0001 | hard_housing | ... | .PP | P.P | P.P | PPP |
| g3-hard_housing-0005 | hard_housing | PPP | P.P | P.P | ..P | PPP |
| g3-hard_housing-0009 | hard_housing | PPP | PPP | .PP | PPP | PP. |
| g3-hard_housing-0020 | hard_housing | PPP | P.P | PP. | PPP | PPP |
| g3-hard_housing-0025 | hard_housing | .PP | PP. | P.P | P.P | PPP |
| g3-hard_housing-0031 | hard_housing | ..P | PP. | ..P | ... | P.P |
| g3-hard_housing-0034 | hard_housing | PP. | .PP | PP. | P.P | PPP |
| g3-hard_housing-0038 | hard_housing | ... | .PP | ... | PPP | PPP |
| g3-hard_plate-0004 | hard_plate | ..P | PP. | ..P | PPP | P.P |
| g3-hard_plate-0015 | hard_plate | P.. | ..P | PPP | PPP | PPP |
| g3-hard_plate-0017 | hard_plate | PPP | P.P | ..P | P.P | PPP |
| g3-hard_plate-0024 | hard_plate | P.P | P.P | PPP | .PP | PPP |
| g3-hard_plate-0030 | hard_plate | .PP | PPP | .PP | PPP | PP. |
| gen-hard_housing-0000 | hard_housing | PPP | P.P | P.P | ..P | PPP |
| gen-hard_housing-0002 | hard_housing | PPP | P.P | ..P | PPP | PPP |
| gen-hard_housing-0009 | hard_housing | .PP | PPP | ..P | PP. | .PP |
| gen-hard_housing-0015 | hard_housing | PPP | PPP | .PP | PPP | PPP |
| gen-hard_housing-0025 | hard_housing | .PP | PP. | P.P | P.P | PP. |
| gen-hard_housing-0035 | hard_housing | P.P | .P. | PPP | PPP | PPP |
| gen-hard_housing-0039 | hard_housing | P.P | P.P | P.P | PPP | PPP |
| gen-hard_housing-0045 | hard_housing | .PP | PP. | PPP | PPP | PPP |
| gen-hard_plate-0004 | hard_plate | PPP | .PP | .P. | PP. | PPP |
| gen-hard_plate-0006 | hard_plate | P.P | .PP | ..P | P.P | PP. |
| gen-hard_plate-0018 | hard_plate | P.P | P.. | .PP | P.P | PPP |
| gen-hard_plate-0028 | hard_plate | P.P | PP. | ..P | PPP | PP. |
| gen-hard_plate-0034 | hard_plate | .PP | PP. | P.P | P.P | PPP |
| gen-hard_plate-0046 | hard_plate | P.P | PPP | .PP | ..P | PPP |
| gen-hard_plate-0049 | hard_plate | PPP | ... | PP. | .PP | PPP |

`P` = constraint-satisfaction pass; one column per repeat.

## Per-family pass rate (pooled over repeats)

| family | B0 | B1 | B2 | B3 | B4 |
|---|---|---|---|---|---|
| hard_housing | 33/48 | 34/48 | 29/48 | 36/48 | 44/48 |
| hard_plate | 25/36 | 22/36 | 21/36 | 27/36 | 32/36 |

## Pairwise comparisons (task x repeat observations)

| comparison | fixed | broken | one-sided sign-test p |
|---|---|---|---|
| B0 → B1 | 20 | 22 | 0.67802 |
| B0 → B2 | 12 | 20 | 0.94491 |
| B0 → B3 | 20 | 15 | 0.24978 |
| B0 → B4 | 23 | 5 | 0.00046 |
| B1 → B2 | 19 | 25 | 0.85439 |
| B1 → B3 | 22 | 15 | 0.16200 |
| B1 → B4 | 26 | 6 | 0.00027 |
| B2 → B3 | 22 | 9 | 0.01472 |
| B2 → B4 | 31 | 5 | 0.00001 |
| B3 → B4 | 20 | 7 | 0.00958 |

> Observations are task × repeat and therefore not independent; treat the p-values as descriptive, not confirmatory.
