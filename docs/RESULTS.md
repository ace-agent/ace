# Experiment results (pre-experiment)

Hard composition tasks (15, B0-calibrated to pass rates 1/3-2/3). Adaptation on 10 disjoint hard tasks, 16k token budget, 1 repeat.

| group | constraint satisfaction | execution success | valid shape | playbook entries | non-parametric | LLM calls | prompt tok | completion tok |
|---|---|---|---|---|---|---|---|---|
| B0 | 0.533 | 0.600 | 0.600 | 0 | 0.000 | 15 | 25202 | 144785 |
| B3 | 0.733 | 0.800 | 0.800 | 19 | 0.000 | 15 | 62792 | 128695 |
| B4 | 1.000 | 1.000 | 1.000 | 22 | 0.000 | 15 | 72647 | 89863 |

## Per-task outcomes

| task | B0 | B3 | B4 |
|---|---|---|---|
| gen-hard_housing-0000 | . | P | P |
| gen-hard_housing-0002 | P | P | P |
| gen-hard_housing-0009 | . | P | P |
| gen-hard_housing-0015 | P | P | P |
| gen-hard_housing-0025 | P | P | P |
| gen-hard_housing-0035 | . | P | P |
| gen-hard_housing-0039 | P | P | P |
| gen-hard_housing-0045 | P | P | P |
| gen-hard_plate-0004 | . | . | P |
| gen-hard_plate-0006 | . | P | P |
| gen-hard_plate-0018 | . | P | P |
| gen-hard_plate-0028 | . | . | P |
| gen-hard_plate-0034 | P | . | P |
| gen-hard_plate-0046 | P | . | P |
| gen-hard_plate-0049 | P | P | P |

## Notes

- B0 -> B4: 7 tasks fixed, 0 broken (one-sided sign test p = 0.0078).
- B0 -> B3: 5 fixed, 2 broken (p = 0.227); B3 -> B4: 4 fixed, 0 broken (p = 0.0625).
- Single repeat, within-family adaptation; cross-family and repeats are pending.
- Numbers come from results/*/metrics.json, not hand-written.
