# Ablations on the 28-task calibrated set (2 repeats, 16k budget)

| group | description | constraint satisfaction | hard_housing | hard_plate |
|---|---|---|---|---|
| B0 | no memory | 0.607 | 20/32 | 14/24 |
| B3 | text-only reflection | 0.679 | 22/32 | 16/24 |
| B4 | full method (evidence + CAD playbook + curation) | 0.946 | 30/32 | 23/24 |
| A2 | B4 without applicability metadata | 0.839 | 27/32 | 20/24 |
| A3 | B4 without dedup/promotion/retirement/pruning | 0.893 | 31/32 | 19/24 |

| comparison | fixed | broken | one-sided sign-test p |
|---|---|---|---|
| B4 vs A2 (favours B4) | 8 | 2 | 0.0547 |
| B4 vs A3 (favours B4) | 6 | 3 | 0.2539 |
| A2 vs A3 (favours A2) | 5 | 8 | 0.8666 |
| B4 vs B3 (favours B4) | 17 | 2 | 0.0004 |

Reading:

* A2 (no applicability) loses 0.107 to B4, 8 tasks broken vs 2 fixed (p = 0.055):
  the structured applicability metadata is what makes retrieval pick the right entry.
* A3 (no curation) loses only 0.053 (p = 0.25): with 10 adaptation samples there is
  little duplication/promotion pressure, so the curated bookkeeping mostly matters for
  the plate family (19/24 vs 23/24).
* Both ablations stay well above B3 (0.679): the dominant contribution is evidence-
  grounded feedback plus having a book at all, not the curation heuristics.
