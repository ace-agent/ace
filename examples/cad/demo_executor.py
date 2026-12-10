"""Phase 2 demo: run the example programs through the CAD executor.

No LLM and no API key involved. Each task is graded by the deterministic
validator, and every run directory keeps program.py / model.step /
execution.json / geometry_report.json for inspection.

Usage (PowerShell, from the repository root)::

    & C:\\ProgramData\\anaconda3\\envs\\cad_agent\\python.exe examples\\cad\\demo_executor.py

Exit code is 0 only when every example passes its constraints.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from cadkit.executor import execute_program, make_run_dir  # noqa: E402
from cadkit.task_schema import load_task  # noqa: E402

# (task file, matching reference program), both relative to examples/cad/
CASES = [
    ("tasks/box_60x40x10.json", "programs/box_plain.py"),
    ("tasks/fillet_vertical_edges_r3.json", "programs/box_fillet_r3.py"),
    ("tasks/hole_d6_through.json", "programs/box_hole_d6.py"),
    ("tasks/fillet_and_hole_001.json", "programs/box_fillet_hole.py"),
]


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the Phase 2 cadkit examples")
    parser.add_argument(
        "--out",
        default=str(REPO_ROOT / ".scratch" / "runs"),
        help="root directory for run artifacts",
    )
    parser.add_argument("--timeout", type=float, default=120.0)
    args = parser.parse_args()

    base = REPO_ROOT / "examples" / "cad"
    failures = 0

    for task_rel, program_rel in CASES:
        task = load_task(base / task_rel)
        program = (base / program_rel).read_text(encoding="utf-8")
        run_dir = make_run_dir(args.out, prefix=task.task_id)

        result = execute_program(program, task=task, workdir=run_dir, timeout_s=args.timeout)
        passed = result["constraints"]["passed"] is True
        failures += 0 if passed else 1

        print(f"\n=== {task.task_id} <- {program_rel} ===")
        print(f"status        : {result['status']}")
        print(f"failure_type  : {result['failure_type']}")
        print(f"constraints   : {'PASS' if passed else 'FAIL'}")
        for check in result["constraints"]["checks"]:
            actual = check["actual"]
            if isinstance(actual, float):
                actual = f"{actual:.6f}"
            print(
                f"  - {check['name']:22s} {'ok ' if check['passed'] else 'BAD'} "
                f"expected={check['expected']} actual={actual}"
            )
        report = result["report"]
        if report.get("shape"):
            print(
                f"geometry      : solids={report['shape']['solid_count']} "
                f"volume={report['shape']['volume']:.6f} "
                f"bbox={report['shape']['bbox_size']}"
            )
            print(
                f"topology      : faces={report['topology']['faces']} "
                f"cylinders={len(report['topology']['cylinders'])}"
            )
        print(f"artifacts     : {result['workdir']}")

    print(f"\n{'=' * 60}")
    print(f"examples run: {len(CASES)} | failed: {failures}")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
