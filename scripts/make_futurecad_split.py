"""Create the fixed FutureCAD train / val / test split.

Reads ``data/curated/futurecad_50.jsonl`` (produced by
scripts/import_futurecad.py), assigns feature strata and writes:

    data/curated/futurecad_adapt_train.jsonl   (25)
    data/curated/futurecad_adapt_val.jsonl     (5)
    data/curated/futurecad_test.jsonl          (20)
    data/curated/futurecad_config.json         (dataset key: futurecad)
    data/curated/futurecad_split_manifest.json (seed, strata, assignments)

Rules
-----
* strata from the reference program: ``arc_heavy`` (>=2 threePointArc),
  ``revolve_other`` (revolve(...) or exactly one threePointArc),
  ``prismatic`` (no arcs / no revolve);
* allocation by stratum (25 train / 5 val / 20 test):
      arc_heavy      8 / 2 / 7
      revolve_other  3 / 1 / 2
      prismatic     14 / 2 / 11
* near-duplicate geometry groups (same solid count / rounded bbox / volume /
  area) stay together in train (they do not inflate the test set);
* the two two-solid tasks are split: fc-0005 -> train, fc-0030 -> test, so the
  multi-solid case is represented on both sides;
* everything else is a seeded random draw (random.Random(20261217)).

Run:
    python scripts/make_futurecad_split.py
"""

from __future__ import annotations

import json
import random
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Tuple

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

SEED = 20261217
SOURCE = REPO_ROOT / "data" / "curated" / "futurecad_50.jsonl"
OUT_DIR = REPO_ROOT / "data" / "curated"

ALLOCATION = {
    "arc_heavy": {"train": 8, "val": 2, "test": 7},
    "revolve_other": {"train": 3, "val": 1, "test": 2},
    "prismatic": {"train": 14, "val": 2, "test": 11},
}

STRATUM_DESCRIPTIONS = {
    "arc_heavy": "reference program uses >= 2 threePointArc calls (free-form arc profiles)",
    "revolve_other": "reference program uses revolve(...) or exactly one threePointArc",
    "prismatic": "no threePointArc and no revolve (extruded prismatic / cylindrical parts)",
}


def stratum_of(task: Dict[str, Any]) -> str:
    code = (task.get("metadata") or {}).get("_reference_program") or ""
    arcs = code.count("threePointArc")
    if arcs >= 2:
        return "arc_heavy"
    if "revolve(" in code or arcs == 1:
        return "revolve_other"
    return "prismatic"


def geometry_signature(task: Dict[str, Any]) -> Tuple[Any, ...]:
    c = task.get("constraints") or {}
    b = c.get("bbox_size") or {}
    return (
        int(c.get("expected_solid_count", 0)),
        tuple(round(float(b.get(axis, 0.0)), 1) for axis in "xyz"),
        round(float((c.get("volume") or {}).get("target", 0.0)), 1),
        round(float((c.get("area") or {}).get("target", 0.0)), 1),
    )


def main() -> int:
    tasks = [json.loads(line) for line in SOURCE.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
    by_id = {t["task_id"]: t for t in tasks}
    assert len(tasks) == len(by_id) == 50

    strata: Dict[str, List[str]] = defaultdict(list)
    for task in tasks:
        s = stratum_of(task)
        task.setdefault("metadata", {})["_stratum"] = s
        task["metadata"]["family"] = s
        strata[s].append(task["task_id"])

    # near-duplicate geometry groups (size > 1) -> keep together in train
    sig_groups: Dict[Tuple[Any, ...], List[str]] = defaultdict(list)
    for task in tasks:
        sig_groups[geometry_signature(task)].append(task["task_id"])
    duplicate_groups = [sorted(ids) for ids in sig_groups.values() if len(ids) > 1]

    forced_train = {tid for group in duplicate_groups for tid in group}
    forced_test = {"fc-0030"}
    forced_train |= {"fc-0005"}

    rng = random.Random(SEED)
    split: Dict[str, str] = {}
    for stratum in ("arc_heavy", "revolve_other", "prismatic"):
        ids = list(strata[stratum])
        quota = ALLOCATION[stratum]
        chosen_train = sorted(forced_train & set(ids))
        chosen_test = sorted(forced_test & set(ids))
        # sanity: forced ids belong to one stratum only / are in this stratum
        remaining = [tid for tid in ids if tid not in forced_train and tid not in forced_test]
        extra_train = quota["train"] - len(chosen_train)
        extra_val = quota["val"]
        extra_test = quota["test"] - len(chosen_test)
        assert extra_train >= 0 and extra_val >= 0 and extra_test >= 0
        assert extra_train + extra_val + extra_test == len(remaining), (stratum, extra_train, extra_val, extra_test, len(remaining))
        shuffled = remaining[:]
        rng.shuffle(shuffled)
        chosen_train += sorted(shuffled[:extra_train])
        chosen_val = sorted(shuffled[extra_train:extra_train + extra_val])
        chosen_test += sorted(shuffled[extra_train + extra_val:extra_train + extra_val + extra_test])
        for tid in chosen_train:
            split[tid] = "train"
        for tid in chosen_val:
            split[tid] = "val"
        for tid in chosen_test:
            split[tid] = "test"

    assert set(split) == set(by_id)
    from collections import Counter
    counts = Counter(split.values())
    assert counts == {"train": 25, "val": 5, "test": 20}, counts

    # duplicate groups must stay on one side; (here: all in train)
    for group in duplicate_groups:
        sides = {split[tid] for tid in group}
        assert len(sides) == 1 and sides == {"train"}, (group, sides)

    # write split copies with metadata.split updated
    outputs = {
        "train": OUT_DIR / "futurecad_adapt_train.jsonl",
        "val": OUT_DIR / "futurecad_adapt_val.jsonl",
        "test": OUT_DIR / "futurecad_test.jsonl",
    }
    for name, path in outputs.items():
        subset = [t for t in tasks if split[t["task_id"]] == name]
        subset.sort(key=lambda t: t["task_id"])
        for task in subset:
            task["metadata"]["split"] = name
        path.write_text("\n".join(json.dumps(t, ensure_ascii=False, sort_keys=True) for t in subset) + "\n", encoding="utf-8")

    # keep the 50-task source file in sync (family/_stratum, split unassigned)
    ordered = sorted(tasks, key=lambda t: t["task_id"])
    SOURCE.write_text("\n".join(json.dumps(t, ensure_ascii=False, sort_keys=True) for t in ordered) + "\n", encoding="utf-8")

    config = {
        "futurecad": {
            "train_data": "data/curated/futurecad_adapt_train.jsonl",
            "val_data": "data/curated/futurecad_adapt_val.jsonl",
            "test_data": "data/curated/futurecad_test.jsonl",
        }
    }
    (OUT_DIR / "futurecad_config.json").write_text(json.dumps(config, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    manifest = {
        "source_file": str(SOURCE.relative_to(REPO_ROOT)),
        "source_sha256": __import__("hashlib").sha256(SOURCE.read_bytes()).hexdigest(),
        "seed": SEED,
        "total": len(tasks),
        "counts": dict(counts),
        "strata": {s: sorted(strata[s]) for s in ("arc_heavy", "revolve_other", "prismatic")},
        "stratum_descriptions": STRATUM_DESCRIPTIONS,
        "allocation_by_stratum": ALLOCATION,
        "duplicate_geometry_groups_forced_train": duplicate_groups,
        "forced_train": sorted(forced_train),
        "forced_test": sorted(forced_test),
        "assignments": {t["task_id"]: {"split": split[t["task_id"]], "stratum": t["metadata"]["_stratum"]} for t in ordered},
    }
    (OUT_DIR / "futurecad_split_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print("counts:", dict(counts))
    for s in ("arc_heavy", "revolve_other", "prismatic"):
        print(s, {k: sum(1 for tid in strata[s] if split[tid] == k) for k in ("train", "val", "test")})
    print("duplicate groups (forced train):", duplicate_groups)
    print("test ids:", sorted(tid for tid in split if split[tid] == "test"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
