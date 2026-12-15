# Cross-family transfer (clean adaptation sets)

Adaptation uses 10 tasks from one family (clean set, disjoint from test); evaluation uses all test tasks of the
other family (16 housing / 12 plate). Single repeat; B0 baselines are pooled over the 3 clean_main B0 repeats.

| direction | test family | B0 | B4 cross-family | B4 same-family (ref) | vs B0 |
|---|---|---|---|---|---|
| plate -> housing | hard_housing (16) | 0.688 | 1.000 | 0.875 | +7/-0 p=0.008 |
| housing -> plate | hard_plate (12) | 0.694 | 0.667 | 0.958 | +3/-4 p=0.773 |

## Reading

* plate -> housing: 16/16 = 1.000 vs B0 0.688 (+7/-0 vs B0 r1, one-sided p = 0.008) - strong positive transfer;
  the plate playbook's rules about pocket/fillet corner cylinders and through-hole ordering carry over to housing;
* housing -> plate: 8/12 = 0.667 vs B0 0.694 (+3/-4, p = 0.77) - no transfer;
  the housing playbook's operation order (stock -> pocket -> fillet -> bores) is less useful for plates, whose
  failures concentrate on hole positions and volume accounting;
* transfer is asymmetric in this probe - transferability depends on which mechanisms the source family's
  playbook encodes, not on adaptation volume alone.

Caveat: single repeat per direction; n = 16 and 12 test tasks. Treat as directional evidence.
