"""Build the CAD seed task dataset with kernel-computed ground truth.

Ground truth (solid count, bounding box, volume) is measured by running each
reference program through CadQuery/OCP; nothing is typed in by hand. Re-run this
script whenever the reference programs change::

    & C:\\ProgramData\\anaconda3\\envs\\cad_agent\\python.exe scripts\\build_seed_tasks.py

Outputs:
    eval/cad/data/cad_seed_{train,val,test}.jsonl
    eval/cad/data/cad_config.json

Split policy (15 / 7 / 8): train tasks are the adaptation set, val tasks are
same-family variations, test tasks contain unseen parameter combinations and
cross-family combinations (see docs/PHASE6_PLAN.md §5).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import cadquery as cq  # noqa: E402

from cadkit.features import derive_constraints_from_report  # noqa: E402
from cadkit.geometry_inspector import inspect_workplane  # noqa: E402
from cadkit.sandbox import check_program_source  # noqa: E402

DATA_DIR = REPO_ROOT / "eval" / "cad" / "data"

BOX = 'cq.Workplane("XY").box(60, 40, 10)'
CENTRE = {"origin": "part_centre", "axes": {"x": "length", "y": "width", "z": "height"}}
BASE = {"origin": "base_centre", "axes": {"x": "radial", "y": "radial", "z": "cylinder_axis"}}


# ---------------------------------------------------------------------------
# (id, split, family, difficulty, tags, instruction, coordinate system, program)
# ---------------------------------------------------------------------------
TASKS = [
    # -- basic bodies / extrusions -----------------------------------------
    (
        "cad-seed-001", "train", "basic", "easy", ["primitive", "box"],
        "Create a rectangular block 60 mm (X) by 40 mm (Y) by 10 mm (Z), centred at "
        "the origin, with faces perpendicular to the X, Y and Z axes.",
        CENTRE,
        f'import cadquery as cq\n\nresult = {BOX}\n',
    ),
    (
        "cad-seed-002", "train", "basic", "easy", ["primitive", "cylinder"],
        "Create an upright cylinder of diameter 40 mm and height 20 mm whose base "
        "lies on the XY plane and whose axis is the Z axis.",
        BASE,
        'import cadquery as cq\n\nresult = cq.Workplane("XY").circle(20).extrude(20)\n',
    ),
    (
        "cad-seed-003", "train", "basic", "medium", ["profile", "extrude", "l_shape"],
        "Extrude an L-shaped profile 10 mm thick. The profile lies in the XY plane: "
        "a 60 mm x 15 mm leg along the X axis plus a 25 mm x 25 mm leg going up in Y, "
        "outer corner at the origin.",
        {"origin": "profile_outer_corner", "axes": {"x": "length", "y": "height", "z": "extrusion"}},
        'import cadquery as cq\n\n'
        'result = (\n'
        '    cq.Workplane("XY")\n'
        '    .polyline([(0, 0), (60, 0), (60, 15), (25, 15), (25, 40), (0, 40)])\n'
        '    .close()\n'
        '    .extrude(10)\n'
        ')\n',
    ),
    (
        "cad-seed-004", "train", "hole", "easy", ["hole", "through_hole"],
        "Create a 60 x 40 x 10 mm block centred at the origin and drill a single "
        "6 mm diameter hole through it along the Z axis at the centre of the top face.",
        CENTRE,
        f'import cadquery as cq\n\nresult = {BOX}.faces(">Z").workplane().hole(6)\n',
    ),
    (
        "cad-seed-005", "train", "hole", "medium", ["hole", "pattern"],
        "Create a 60 x 40 x 10 mm block centred at the origin and drill four 5 mm "
        "diameter through holes on the top face at (+-20, +-12) mm.",
        CENTRE,
        'import cadquery as cq\n\n'
        'result = (\n'
        f'    {BOX}\n'
        '    .faces(">Z").workplane()\n'
        '    .pushPoints([(-20, -12), (20, -12), (20, 12), (-20, 12)])\n'
        '    .hole(5)\n'
        ')\n',
    ),
    (
        "cad-seed-006", "train", "fillet", "medium", ["fillet", "vertical_edges"],
        "Create a 60 x 40 x 10 mm block centred at the origin, then fillet its four "
        "vertical edges with radius 3 mm.",
        CENTRE,
        f'import cadquery as cq\n\nresult = {BOX}.edges("|Z").fillet(3)\n',
    ),
    (
        "cad-seed-007", "val", "fillet", "medium", ["chamfer", "vertical_edges"],
        "Create a 60 x 40 x 10 mm block centred at the origin, then chamfer its four "
        "vertical edges with a 2 mm chamfer.",
        CENTRE,
        f'import cadquery as cq\n\nresult = {BOX}.edges("|Z").chamfer(2)\n',
    ),
    (
        "cad-seed-008", "val", "boss", "medium", ["boss", "union"],
        "Create a 60 x 40 x 10 mm block centred at the origin and add a 20 mm "
        "diameter cylindrical boss, 5 mm tall, centred on the top face.",
        CENTRE,
        f'import cadquery as cq\n\nresult = {BOX}.faces(">Z").workplane().circle(10).extrude(5)\n',
    ),
    (
        "cad-seed-009", "val", "cut", "medium", ["pocket", "cut"],
        "Create a 60 x 40 x 10 mm block centred at the origin and cut a centred "
        "rectangular pocket 30 mm (X) by 20 mm (Y) and 5 mm deep into the top face.",
        CENTRE,
        f'import cadquery as cq\n\nresult = {BOX}.faces(">Z").workplane().rect(30, 20).cutBlind(-5)\n',
    ),
    (
        "cad-seed-010", "test", "cut", "hard", ["slot", "cut"],
        "Create a 60 x 40 x 10 mm block centred at the origin and cut a straight slot "
        "through it. The slot follows the X axis, is 30 mm long and 8 mm wide, and is "
        "cut through the whole thickness.",
        CENTRE,
        f'import cadquery as cq\n\nresult = {BOX}.faces(">Z").workplane().slot2D(30, 8).cutThruAll()\n',
    ),
    (
        "cad-seed-011", "test", "combo", "hard", ["fillet", "hole", "combination"],
        "Create a 60 x 40 x 10 mm block centred at the origin, fillet its four "
        "vertical edges with radius 3 mm, then drill a 6 mm diameter through hole at "
        "the centre of the top face.",
        CENTRE,
        'import cadquery as cq\n\n'
        f'result = {BOX}.edges("|Z").fillet(3)\n'
        'result = result.faces(">Z").workplane().hole(6)\n',
    ),
    (
        "cad-seed-012", "test", "combo", "hard", ["boss", "hole", "combination"],
        "Create a 60 x 40 x 10 mm block centred at the origin, add a 20 mm diameter "
        "cylindrical boss 5 mm tall on the top face, then drill a 5 mm diameter hole "
        "straight through the boss and the block along the Z axis.",
        CENTRE,
        'import cadquery as cq\n\n'
        f'result = {BOX}.faces(">Z").workplane().circle(10).extrude(5)\n'
        'result = result.faces(">Z").workplane().hole(5)\n',
    ),
    # -- additional basic bodies -------------------------------------------
    (
        "cad-seed-013", "train", "basic", "medium", ["union", "step_block"],
        "Create a stepped block: a 60 x 40 x 10 mm base centred at the origin, plus a "
        "30 x 20 x 10 mm block centred on top of it (the second block starts at the "
        "top face of the first).",
        CENTRE,
        'import cadquery as cq\n\n'
        'result = (\n'
        f'    {BOX}\n'
        '    .union(cq.Workplane("XY").workplane(offset=5).box(30, 20, 10))\n'
        ')\n',
    ),
    (
        "cad-seed-014", "train", "basic", "medium", ["polygon", "extrude"],
        "Extrude a regular hexagonal profile 10 mm thick. The hexagon is inscribed in "
        "a 40 mm diameter circle, is centred at the origin and lies in the XY plane; "
        "extrude along +Z.",
        CENTRE,
        'import cadquery as cq\n\n'
        'result = cq.Workplane("XY").polygon(6, 40).extrude(10)\n',
    ),
    (
        "cad-seed-015", "train", "basic", "medium", ["profile", "extrude", "trapezoid"],
        "Extrude a trapezoidal profile 10 mm thick. The profile lies in the XY plane "
        "with corners (0,0), (60,0), (40,20), (20,20); extrude along +Z.",
        {"origin": "profile_outer_corner", "axes": {"x": "length", "y": "height", "z": "extrusion"}},
        'import cadquery as cq\n\n'
        'result = (\n'
        '    cq.Workplane("XY")\n'
        '    .polyline([(0, 0), (60, 0), (40, 20), (20, 20)])\n'
        '    .close()\n'
        '    .extrude(10)\n'
        ')\n',
    ),
    # -- additional holes ---------------------------------------------------
    (
        "cad-seed-016", "train", "hole", "medium", ["hole", "blind_hole"],
        "Create a 60 x 40 x 10 mm block centred at the origin and drill a 6 mm "
        "diameter blind hole 5 mm deep into the centre of the top face.",
        CENTRE,
        f'import cadquery as cq\n\nresult = {BOX}.faces(">Z").workplane().hole(6, 5)\n',
    ),
    (
        "cad-seed-017", "train", "hole", "medium", ["hole", "two_holes"],
        "Create a 60 x 40 x 10 mm block centred at the origin and drill two 6 mm "
        "diameter through holes on the top face at (-15, 0) and (15, 0) mm.",
        CENTRE,
        'import cadquery as cq\n\n'
        f'result = {BOX}.faces(">Z").workplane().pushPoints([(-15, 0), (15, 0)]).hole(6)\n',
    ),
    (
        "cad-seed-018", "train", "fillet", "medium", ["fillet", "top_edges"],
        "Create a 60 x 40 x 10 mm block centred at the origin and fillet the four "
        "edges of its top face with radius 2 mm.",
        CENTRE,
        f'import cadquery as cq\n\nresult = {BOX}.edges(">Z").fillet(2)\n',
    ),
    (
        "cad-seed-019", "train", "cut", "medium", ["groove", "cut"],
        "Create a 60 x 40 x 10 mm block centred at the origin and cut a straight "
        "groove 10 mm wide and 5 mm deep across the full 40 mm width of the top face; "
        "the groove runs along the Y axis and is centred in X.",
        CENTRE,
        f'import cadquery as cq\n\nresult = {BOX}.faces(">Z").workplane().rect(10, 41).cutBlind(-5)\n',
    ),
    (
        "cad-seed-020", "train", "hole", "medium", ["cylinder", "axial_hole"],
        "Create an upright cylinder of diameter 40 mm and height 20 mm based on the XY "
        "plane, then drill an 8 mm diameter axial through hole.",
        BASE,
        'import cadquery as cq\n\n'
        'result = cq.Workplane("XY").circle(20).extrude(20)\n'
        'result = result.faces(">Z").workplane().hole(8)\n',
    ),
    (
        "cad-seed-021", "train", "cut", "medium", ["slot", "blind_slot"],
        "Create a 60 x 40 x 10 mm block centred at the origin and cut a 30 mm long, "
        "8 mm wide slot 5 mm deep into the centre of the top face, running along X.",
        CENTRE,
        f'import cadquery as cq\n\nresult = {BOX}.faces(">Z").workplane().slot2D(30, 8).cutBlind(-5)\n',
    ),
    # -- additional val tasks ----------------------------------------------
    (
        "cad-seed-022", "val", "hole", "hard", ["counterbore", "hole"],
        "Create a 60 x 40 x 10 mm block centred at the origin and drill a counterbored "
        "hole on the top face at the centre: 6 mm through hole with a 12 mm diameter "
        "counterbore 3 mm deep.",
        CENTRE,
        f'import cadquery as cq\n\nresult = {BOX}.faces(">Z").workplane().cboreHole(6, 12, 3)\n',
    ),
    (
        "cad-seed-023", "val", "hole", "hard", ["hole", "circular_pattern"],
        "Create a 60 x 40 x 10 mm block centred at the origin and drill six 4 mm "
        "diameter through holes evenly spaced on a 12 mm radius circle about the "
        "centre of the top face.",
        CENTRE,
        'import cadquery as cq\nimport math\n\n'
        'points = [\n'
        '    (12 * math.cos(math.radians(a)), 12 * math.sin(math.radians(a)))\n'
        '    for a in range(0, 360, 60)\n'
        ']\n'
        f'result = {BOX}.faces(">Z").workplane().pushPoints(points).hole(4)\n',
    ),
    (
        "cad-seed-024", "val", "cut", "medium", ["slot", "blind_slot"],
        "Create a 60 x 40 x 10 mm block centred at the origin and cut a 40 mm long, "
        "10 mm wide slot 4 mm deep into the centre of the top face, running along X.",
        CENTRE,
        f'import cadquery as cq\n\nresult = {BOX}.faces(">Z").workplane().slot2D(40, 10).cutBlind(-4)\n',
    ),
    (
        "cad-seed-025", "val", "fillet", "medium", ["chamfer", "top_edges"],
        "Create a 60 x 40 x 10 mm block centred at the origin and chamfer the four "
        "edges of its top face with a 1 mm chamfer.",
        CENTRE,
        f'import cadquery as cq\n\nresult = {BOX}.edges(">Z").chamfer(1)\n',
    ),
    # -- additional test tasks ---------------------------------------------
    (
        "cad-seed-026", "test", "hole", "hard", ["hole", "mixed_diameters"],
        "Create a 60 x 40 x 10 mm block centred at the origin and drill four through "
        "holes on the top face with different diameters: 4 mm at (-20,-10), 6 mm at "
        "(20,-10), 8 mm at (20,10) and 5 mm at (-20,10).",
        CENTRE,
        'import cadquery as cq\n\n'
        f'result = {BOX}\n'
        'for x, y, d in ((-20, -10, 4), (20, -10, 6), (20, 10, 8), (-20, 10, 5)):\n'
        '    result = result.faces(">Z").workplane().center(x, y).hole(d)\n',
    ),
    (
        "cad-seed-027", "test", "fillet", "hard", ["fillet", "large_radius"],
        "Create a 60 x 40 x 10 mm block centred at the origin, then fillet its four "
        "vertical edges with radius 5 mm.",
        CENTRE,
        f'import cadquery as cq\n\nresult = {BOX}.edges("|Z").fillet(5)\n',
    ),
    (
        "cad-seed-028", "test", "combo", "hard", ["pocket", "hole", "combination"],
        "Create a 60 x 40 x 10 mm block centred at the origin, cut a centred 30 x 20 mm "
        "pocket 4 mm deep into the top face, then drill a 6 mm diameter hole through "
        "the centre of the pocket floor.",
        CENTRE,
        'import cadquery as cq\n\n'
        f'result = {BOX}.faces(">Z").workplane().rect(30, 20).cutBlind(-4)\n'
        'result = result.faces(">Z").workplane().hole(6)\n',
    ),
    (
        "cad-seed-029", "test", "combo", "hard", ["slot", "hole", "combination"],
        "Create a 60 x 40 x 10 mm block centred at the origin, cut a 30 x 8 mm slot "
        "through the whole thickness along the X axis, then drill a 5 mm diameter "
        "through hole at (20, 0) mm on the top face.",
        CENTRE,
        'import cadquery as cq\n\n'
        f'result = {BOX}.faces(">Z").workplane().slot2D(30, 8).cutThruAll()\n'
        'result = result.faces(">Z").workplane().center(20, 0).hole(5)\n',
    ),
    (
        "cad-seed-030", "test", "combo", "hard", ["boss", "hole", "pattern"],
        "Create a 60 x 40 x 10 mm block centred at the origin, add a 20 mm diameter "
        "boss 5 mm tall on the top face, then drill four 3 mm diameter through holes "
        "at (+-20, +-12) mm.",
        CENTRE,
        'import cadquery as cq\n\n'
        f'result = {BOX}.faces(">Z").workplane().circle(10).extrude(5)\n'
        'result = (\n'
        '    result.faces(">Z").workplane()\n'
        '    .pushPoints([(-20, -12), (20, -12), (20, 12), (-20, 12)])\n'
        '    .hole(3)\n'
        ')\n',
    ),
    # -- harder families (Phase 7A: shell / loft / multi-body / interaction) --
    (
        "cad-seed-031", "train", "shell", "hard", ["shell", "hollow"],
        "Create a 60 x 40 x 20 mm block centred at the origin and hollow it out from "
        "the top face with a uniform 2 mm wall, leaving the top open (a tray).",
        CENTRE,
        'import cadquery as cq\n\n'
        'result = cq.Workplane("XY").box(60, 40, 20).faces(">Z").shell(-2)\n',
    ),
    (
        "cad-seed-032", "train", "shell", "hard", ["pocket", "thin_wall"],
        "Create a 60 x 40 x 10 mm block centred at the origin and cut a 56 x 36 mm "
        "pocket 8 mm deep into the top face, leaving 2 mm walls and a 2 mm floor.",
        CENTRE,
        f'import cadquery as cq\n\nresult = {BOX}.faces(">Z").workplane().rect(56, 36).cutBlind(-8)\n',
    ),
    (
        "cad-seed-033", "val", "loft", "hard", ["loft", "frustum"],
        "Create a conical frustum 10 mm tall: a circular bottom section of diameter "
        "20 mm at Z=0 and a circular top section of diameter 40 mm at Z=10, lofted "
        "between the two.",
        BASE,
        'import cadquery as cq\n\n'
        'result = (\n'
        '    cq.Workplane("XY").circle(10)\n'
        '    .workplane(offset=10).circle(20)\n'
        '    .loft()\n'
        ')\n',
    ),
    (
        "cad-seed-034", "train", "multi_body", "hard", ["multi_body", "two_solids"],
        "Create two separate 20 x 20 x 10 mm blocks in the same part: one centred at "
        "the origin and one centred at (40, 0, 0). They must remain two distinct "
        "solids, not merged.",
        CENTRE,
        'import cadquery as cq\n\n'
        'result = (\n'
        '    cq.Workplane("XY").box(20, 20, 10)\n'
        '    .union(cq.Workplane("XY").center(40, 0).box(20, 20, 10))\n'
        ')\n',
    ),
    (
        "cad-seed-035", "val", "interaction", "hard", ["fillet", "hole", "order"],
        "Create a 60 x 40 x 10 mm block centred at the origin, first drill a 6 mm "
        "through hole at the centre of the top face, then fillet the four vertical "
        "edges with radius 3 mm (in that order).",
        CENTRE,
        'import cadquery as cq\n\n'
        f'result = {BOX}.faces(">Z").workplane().hole(6)\n'
        'result = result.edges("|Z").fillet(3)\n',
    ),
    (
        "cad-seed-036", "test", "interaction", "hard", ["slot", "hole", "intersection"],
        "Create a 60 x 40 x 10 mm block centred at the origin, cut a 30 x 8 mm slot "
        "through the whole thickness along the X axis, then drill a 4 mm diameter "
        "through hole at (15, 0) mm - the hole touches the slot end.",
        CENTRE,
        'import cadquery as cq\n\n'
        f'result = {BOX}.faces(">Z").workplane().slot2D(30, 8).cutThruAll()\n'
        'result = result.faces(">Z").workplane().center(15, 0).hole(4)\n',
    ),
]


def build_task(spec):
    task_id, split, family, difficulty, tags, instruction, coord, program = spec

    violations = check_program_source(program)
    if violations:
        raise ValueError(f"{task_id}: reference program violates policy: {violations}")

    namespace = {"__name__": "__reference_program__"}
    exec(compile(program, f"{task_id}_reference.py", "exec"), namespace)  # noqa: S102 - trusted reference
    workplane = namespace.get("result")
    if workplane is None:
        raise ValueError(f"{task_id}: reference program did not set 'result'")

    report = inspect_workplane(workplane)
    shape = report["shape"]
    if shape["is_null"] or not shape["is_valid"]:
        raise ValueError(f"{task_id}: reference geometry is null or invalid")

    # Level 3 constraints are *derived from the reference geometry*, never typed
    # in: hole count/diameter/positions, through/blind, and (for shelled parts)
    # wall thickness. This is what makes the benchmark able to see a hole that
    # was built in the wrong place.
    derived = derive_constraints_from_report(report, include_wall_thickness=family == "shell")
    constraints = {
        "expected_solid_count": shape["solid_count"],
        "bbox_size": {
            "x": round(shape["bbox_size"][0], 6),
            "y": round(shape["bbox_size"][1], 6),
            "z": round(shape["bbox_size"][2], 6),
        },
        "volume": {"target": round(shape["volume"], 6)},
    }
    constraints.update(derived)

    return {
        "task_id": task_id,
        "instruction": instruction,
        "units": "mm",
        "coordinate_system": coord,
        "constraints": constraints,
        "tolerances": {"length": 0.01, "volume_rel": 0.001},
        "output_format": "step",
        "metadata": {
            "family": family,
            "difficulty": difficulty,
            "tags": tags,
            "split": split,
            "source": "programmatic_reference",
            "license": "CC0-1.0",
            "constraints_derived": sorted(derived),
            "ground_truth_method": (
                f"cadquery {cq.__version__} / OCP kernel: reference program executed "
                "and measured by cadkit.geometry_inspector; Level 3 constraints derived "
                "by cadkit.features"
            ),
            # Private (underscore) metadata is never sent to the model: face/edge
            # counts would leak the expected answer into the prompt.
            "_reference_faces": report["topology"]["faces"],
            "_reference_edges": report["topology"]["edges"],
        },
    }


def main() -> int:
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    built = {"train": [], "val": [], "test": []}
    for spec in TASKS:
        task = build_task(spec)
        built[task["metadata"]["split"]].append(task)
        volume = task["constraints"]["volume"]["target"]
        bbox = task["constraints"]["bbox_size"]
        print(
            f"{task['task_id']:14s} split={task['metadata']['split']:5s} "
            f"family={task['metadata']['family']:6s} "
            f"solids={task['constraints']['expected_solid_count']} "
            f"volume={volume:10.3f} bbox=({bbox['x']}, {bbox['y']}, {bbox['z']})"
        )

    paths = {}
    for split, tasks in built.items():
        path = DATA_DIR / f"cad_seed_{split}.jsonl"
        path.write_text(
            "\n".join(json.dumps(task, ensure_ascii=False, sort_keys=True) for task in tasks)
            + "\n",
            encoding="utf-8",
        )
        paths[split] = str(path.relative_to(REPO_ROOT)).replace("\\", "/")
        print(f"wrote {len(tasks):2d} tasks -> {paths[split]}")

    config = {
        "cad_seed": {
            "train_data": paths["train"],
            "val_data": paths["val"],
            "test_data": paths["test"],
        }
    }
    config_path = DATA_DIR / "cad_config.json"
    config_path.write_text(json.dumps(config, indent=2), encoding="utf-8")
    print(f"wrote {config_path.relative_to(REPO_ROOT)}")
    print(f"total tasks: {sum(len(v) for v in built.values())}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
