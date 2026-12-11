"""Programmatic CAD task generator (docs/DATA_PIPELINE.md step 2).

Instead of asking an LLM to invent tasks, this script composes a reference
program from a family template plus sampled parameters, executes it, and derives
the grading constraints from the resulting geometry. The instruction is generated
from the *same* parameters in three styles, so the text and the geometry cannot
drift apart:

* ``terse``    - dimensions only, no modelling advice
* ``standard`` - engineering sentence naming the features
* ``verbose``  - extra context and redundant restatement

Usage (PowerShell)::

    & C:\\ProgramData\\anaconda3\\envs\\cad_agent\\python.exe scripts\\generate_tasks.py `
        --out data\\curated --count 200 --seed 7
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Tuple

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import cadquery as cq  # noqa: E402

from cadkit.features import derive_constraints_from_report  # noqa: E402
from cadkit.geometry_inspector import inspect_workplane  # noqa: E402
from cadkit.sandbox import check_program_source  # noqa: E402

CENTRE = {"origin": "part_centre", "axes": {"x": "length", "y": "width", "z": "height"}}
BASE = {"origin": "base_centre", "axes": {"x": "radial", "y": "radial", "z": "cylinder_axis"}}

STYLES = ("terse", "standard", "verbose")


# ---------------------------------------------------------------------------
# family definitions: parameters, program, instruction
# ---------------------------------------------------------------------------
def _fmt(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else str(value)


def _box_params(rng: random.Random) -> Dict[str, Any]:
    return {
        "L": rng.choice(range(30, 121, 5)),
        "W": rng.choice(range(20, 81, 5)),
        "H": rng.choice(range(5, 31, 5)),
    }


def _box_program(p: Dict[str, Any]) -> str:
    return f'import cadquery as cq\n\nresult = cq.Workplane("XY").box({p["L"]}, {p["W"]}, {p["H"]})\n'


def _box_instruction(p: Dict[str, Any], style: str) -> str:
    L, W, H = _fmt(p["L"]), _fmt(p["W"]), _fmt(p["H"])
    if style == "terse":
        return f"Block {L} x {W} x {H} mm, centred at the origin."
    if style == "standard":
        return (
            f"Create a rectangular block {L} mm (X) by {W} mm (Y) by {H} mm (Z), "
            "centred at the origin, with faces perpendicular to the X, Y and Z axes."
        )
    return (
        "A fixture plate is required for a test rig. It is a simple prismatic body with "
        f"an overall length of {L} mm, a width of {W} mm and a thickness of {H} mm. "
        f"The block measures {L} x {W} x {H} mm, is centred at the origin and has no "
        "holes, bosses or rounded edges - plain faces only."
    )


def _cylinder_params(rng: random.Random) -> Dict[str, Any]:
    return {"D": rng.choice(range(16, 81, 4)), "H": rng.choice(range(10, 61, 5))}


def _cylinder_program(p: Dict[str, Any]) -> str:
    return (
        'import cadquery as cq\n\n'
        f'result = cq.Workplane("XY").circle({p["D"] / 2:g}).extrude({p["H"]})\n'
    )


def _cylinder_instruction(p: Dict[str, Any], style: str) -> str:
    D, H = _fmt(p["D"]), _fmt(p["H"])
    if style == "terse":
        return f"Cylinder D{D} x H{H} mm, base on XY plane."
    if style == "standard":
        return (
            f"Create an upright cylinder of diameter {D} mm and height {H} mm whose base "
            "lies on the XY plane and whose axis is the Z axis."
        )
    return (
        "A bushing blank is needed for a shaft. It is a solid cylinder: the outside "
        f"diameter is {D} mm and the overall height is {H} mm. The part stands on the XY "
        f"plane, so it is {D} mm across and {H} mm tall, with the axis along Z."
    )


def _holes_params(rng: random.Random) -> Dict[str, Any]:
    L = rng.choice(range(50, 121, 10))
    W = rng.choice(range(40, 81, 10))
    T = rng.choice(range(6, 21, 2))
    d = rng.choice(range(4, 11, 2))
    count = rng.choice((1, 2, 4))
    margin = max(d, 8) + 2
    positions: List[Tuple[float, float]] = [(0.0, 0.0)]
    if count == 2:
        dx = (L / 2) - margin
        positions = [(-dx, 0.0), (dx, 0.0)]
    elif count == 4:
        dx = (L / 2) - margin
        dy = (W / 2) - margin
        positions = [(-dx, -dy), (dx, -dy), (dx, dy), (-dx, dy)]
    return {"L": L, "W": W, "T": T, "d": d, "count": count, "positions": positions}


def _holes_program(p: Dict[str, Any]) -> str:
    points = ", ".join(f"({x:g}, {y:g})" for x, y in p["positions"])
    return (
        'import cadquery as cq\n\n'
        f'result = (\n'
        f'    cq.Workplane("XY").box({p["L"]}, {p["W"]}, {p["T"]})\n'
        '    .faces(">Z").workplane()\n'
        f'    .pushPoints([{points}])\n'
        f'    .hole({p["d"]})\n'
        ')\n'
    )


def _holes_instruction(p: Dict[str, Any], style: str) -> str:
    L, W, T, d = _fmt(p["L"]), _fmt(p["W"]), _fmt(p["T"]), _fmt(p["d"])
    count = p["count"]
    where = "at the centre of the top face" if count == 1 else (
        f"on the top face at {count} positions" if count > 1 else ""
    )
    if style == "terse":
        return f"Plate {L} x {W} x {T} mm, {count} through hole(s) D{d} mm, {where}."
    if style == "standard":
        return (
            f"Create a {L} x {W} x {T} mm block centred at the origin and drill {count} "
            f"through hole(s) of diameter {d} mm {where}."
        )
    return (
        f"A mounting plate {L} mm (X) by {W} mm (Y) by {T} mm (Z) is centred at the origin. "
        f"It carries {count} fixing hole(s), each {d} mm in diameter, drilled straight "
        f"through the thickness {where}. Plate size {L} x {W} x {T} mm."
    )


def _pocket_params(rng: random.Random) -> Dict[str, Any]:
    L = rng.choice(range(50, 121, 10))
    W = rng.choice(range(40, 81, 10))
    T = rng.choice(range(10, 31, 5))
    pw = rng.choice(range(max(10, int(L * 0.3)), int(L * 0.7), 5))
    pd = rng.choice(range(max(10, int(W * 0.3)), int(W * 0.7), 5))
    depth = rng.choice(range(2, max(3, T - 2), 2))
    return {"L": L, "W": W, "T": T, "pw": pw, "pd": pd, "depth": depth}


def _pocket_program(p: Dict[str, Any]) -> str:
    return (
        'import cadquery as cq\n\n'
        f'result = cq.Workplane("XY").box({p["L"]}, {p["W"]}, {p["T"]})\n'
        f'result = result.faces(">Z").workplane().rect({p["pw"]}, {p["pd"]}).cutBlind(-{p["depth"]})\n'
    )


def _pocket_instruction(p: Dict[str, Any], style: str) -> str:
    L, W, T, pw, pd, depth = (_fmt(p[k]) for k in ("L", "W", "T", "pw", "pd", "depth"))
    if style == "terse":
        return f"Plate {L} x {W} x {T} mm, centred pocket {pw} x {pd} mm, {depth} mm deep."
    if style == "standard":
        return (
            f"Create a {L} x {W} x {T} mm block centred at the origin and cut a centred "
            f"rectangular pocket {pw} mm (X) by {pd} mm (Y) and {depth} mm deep into the top face."
        )
    return (
        f"A housing base {L} mm by {W} mm by {T} mm is centred at the origin. A rectangular "
        f"recess {pw} x {pd} mm, {depth} mm deep, is machined into the top face, centred in "
        f"X and Y. Overall envelope stays {L} x {W} x {T} mm."
    )


def _slot_params(rng: random.Random) -> Dict[str, Any]:
    L = rng.choice(range(50, 121, 10))
    W = rng.choice(range(40, 81, 10))
    T = rng.choice(range(6, 21, 2))
    width = rng.choice(range(4, 13, 2))
    length = rng.choice(range(20, int(L * 0.7), 5))
    through = rng.random() < 0.5
    depth = 0 if through else rng.choice(range(2, max(3, T - 1), 2))
    return {"L": L, "W": W, "T": T, "width": width, "length": length,
            "through": through, "depth": depth}


def _slot_program(p: Dict[str, Any]) -> str:
    cut = "cutThruAll()" if p["through"] else f'cutBlind(-{p["depth"]})'
    return (
        'import cadquery as cq\n\n'
        f'result = cq.Workplane("XY").box({p["L"]}, {p["W"]}, {p["T"]})\n'
        f'result = result.faces(">Z").workplane().slot2D({p["length"]}, {p["width"]}).{cut}\n'
    )


def _slot_instruction(p: Dict[str, Any], style: str) -> str:
    L, W, T = _fmt(p["L"]), _fmt(p["W"]), _fmt(p["T"])
    length, width = _fmt(p["length"]), _fmt(p["width"])
    kind = "through the whole thickness" if p["through"] else f"{_fmt(p['depth'])} mm deep"
    if style == "terse":
        return f"Plate {L} x {W} x {T} mm, slot {length} x {width} mm along X, {kind}."
    if style == "standard":
        return (
            f"Create a {L} x {W} x {T} mm block centred at the origin and cut a slot {length} mm "
            f"long and {width} mm wide along the X axis, {kind}."
        )
    return (
        f"A slide plate {L} mm (X) by {W} mm (Y) by {T} mm (Z) is centred at the origin. "
        f"A straight slot {length} mm long and {width} mm wide runs along X, {kind}; the "
        f"envelope of the plate remains {L} x {W} x {T} mm."
    )


def _boss_params(rng: random.Random) -> Dict[str, Any]:
    L = rng.choice(range(50, 121, 10))
    W = rng.choice(range(40, 81, 10))
    T = rng.choice(range(6, 21, 2))
    d = rng.choice(range(10, min(31, L // 2), 2))
    h = rng.choice(range(3, 11, 2))
    return {"L": L, "W": W, "T": T, "d": d, "h": h}


def _boss_program(p: Dict[str, Any]) -> str:
    return (
        'import cadquery as cq\n\n'
        f'result = cq.Workplane("XY").box({p["L"]}, {p["W"]}, {p["T"]})\n'
        f'result = result.faces(">Z").workplane().circle({p["d"] / 2:g}).extrude({p["h"]})\n'
    )


def _boss_instruction(p: Dict[str, Any], style: str) -> str:
    L, W, T, d, h = (_fmt(p[k]) for k in ("L", "W", "T", "d", "h"))
    total = _fmt(p["T"] + p["h"])
    if style == "terse":
        return f"Plate {L} x {W} x {T} mm, boss D{d} x {h} mm on top, total height {total} mm."
    if style == "standard":
        return (
            f"Create a {L} x {W} x {T} mm block centred at the origin and add a {d} mm "
            f"diameter cylindrical boss {h} mm tall on the top face."
        )
    return (
        f"A cover plate {L} mm by {W} mm by {T} mm is centred at the origin. A cylindrical "
        f"boss of diameter {d} mm and height {h} mm stands on its top face, centred in X and "
        f"Y, so the overall height becomes {total} mm and the envelope is {L} x {W} x {total} mm."
    )


def _fillet_params(rng: random.Random) -> Dict[str, Any]:
    L = rng.choice(range(40, 121, 10))
    W = rng.choice(range(30, 81, 10))
    T = rng.choice(range(6, 21, 2))
    r = rng.choice([value for value in range(1, 8) if value < min(L, W) / 2 - 1])
    return {"L": L, "W": W, "T": T, "r": r}


def _fillet_program(p: Dict[str, Any]) -> str:
    return (
        'import cadquery as cq\n\n'
        f'result = cq.Workplane("XY").box({p["L"]}, {p["W"]}, {p["T"]}).edges("|Z").fillet({p["r"]})\n'
    )


def _fillet_instruction(p: Dict[str, Any], style: str) -> str:
    L, W, T, r = (_fmt(p[k]) for k in ("L", "W", "T", "r"))
    if style == "terse":
        return f"Block {L} x {W} x {T} mm, vertical edges filleted R{r}."
    if style == "standard":
        return (
            f"Create a {L} x {W} x {T} mm block centred at the origin, then fillet its four "
            f"vertical edges with radius {r} mm."
        )
    return (
        f"A machined pad {L} mm by {W} mm by {T} mm is centred at the origin. For handling "
        f"safety all four upright (vertical) edges are rounded with a {r} mm radius; the "
        f"plan dimensions stay {L} x {W} mm and the height stays {T} mm."
    )


def _chamfer_params(rng: random.Random) -> Dict[str, Any]:
    L = rng.choice(range(40, 121, 10))
    W = rng.choice(range(30, 81, 10))
    T = rng.choice(range(8, 21, 2))
    c = rng.choice([value for value in (1, 2, 3) if value < T / 2])
    return {"L": L, "W": W, "T": T, "c": c}


def _chamfer_program(p: Dict[str, Any]) -> str:
    return (
        'import cadquery as cq\n\n'
        f'result = cq.Workplane("XY").box({p["L"]}, {p["W"]}, {p["T"]}).edges("|Z").chamfer({p["c"]})\n'
    )


def _chamfer_instruction(p: Dict[str, Any], style: str) -> str:
    L, W, T, c = (_fmt(p[k]) for k in ("L", "W", "T", "c"))
    if style == "terse":
        return f"Block {L} x {W} x {T} mm, vertical edges chamfered C{c}."
    if style == "standard":
        return (
            f"Create a {L} x {W} x {T} mm block centred at the origin, then chamfer its four "
            f"vertical edges with a {c} mm chamfer."
        )
    return (
        f"A base block {L} mm by {W} mm by {T} mm is centred at the origin. All four vertical "
        f"edges receive a {c} mm chamfer to break the corners; the overall size remains "
        f"{L} x {W} x {T} mm."
    )


def _cylinder_hole_params(rng: random.Random) -> Dict[str, Any]:
    D = rng.choice(range(20, 81, 4))
    H = rng.choice(range(10, 61, 5))
    d = rng.choice([value for value in range(4, D // 2, 2)])
    return {"D": D, "H": H, "d": d}


def _cylinder_hole_program(p: Dict[str, Any]) -> str:
    return (
        'import cadquery as cq\n\n'
        f'result = cq.Workplane("XY").circle({p["D"] / 2:g}).extrude({p["H"]})\n'
        'result = result.faces(">Z").workplane().hole(' + f'{p["d"]})\n'
    )


def _cylinder_hole_instruction(p: Dict[str, Any], style: str) -> str:
    D, H, d = _fmt(p["D"]), _fmt(p["H"]), _fmt(p["d"])
    if style == "terse":
        return f"Cylinder D{D} x H{H} mm, axial through hole D{d}."
    if style == "standard":
        return (
            f"Create an upright cylinder of diameter {D} mm and height {H} mm based on the XY "
            f"plane, then drill a {d} mm diameter axial through hole."
        )
    return (
        f"A spacer sleeve is made from a solid cylinder: outside diameter {D} mm, height "
        f"{H} mm, standing on the XY plane. A {d} mm diameter hole is drilled along the axis "
        f"through the full height, so the blank is {D} x {H} mm before drilling."
    )



# ---------------------------------------------------------------------------
# hard composition families (multiple interacting features + tight tolerance)
# ---------------------------------------------------------------------------
def _hard_plate_params(rng: random.Random) -> Dict[str, Any]:
    L = rng.choice(range(70, 111, 10))
    W = rng.choice(range(40, 71, 10))
    T = rng.choice(range(10, 21, 2))
    return {
        "L": L, "W": W, "T": T,
        "px": rng.choice(range(int(L * 0.3), int(L * 0.45), 5)),
        "py": rng.choice(range(int(W * 0.2), int(W * 0.35), 5)),
        "d1": rng.choice((4, 5, 6)),
        "d2": rng.choice((5, 6, 8)),
        "pw": rng.choice(range(20, 41, 5)),
        "pd": rng.choice(range(14, 31, 4)),
        "depth": rng.choice((4, 5, 6)),
        "r": rng.choice((2, 3)),
    }


def _hard_plate_program(p: Dict[str, Any]) -> str:
    return (
        'import cadquery as cq\n\n'
        f'result = cq.Workplane("XY").box({p["L"]}, {p["W"]}, {p["T"]})\n'
        f'result = result.faces(">Z").workplane().pushPoints([(-{p["px"]}, -{p["py"]}), ({p["px"]}, -{p["py"]})]).hole({p["d1"]})\n'
        f'result = result.faces(">Z").workplane().rect({p["pw"]}, {p["pd"]}).cutBlind(-{p["depth"]})\n'
        f'result = result.faces(">Z").workplane().center(0, {p["py"]}).hole({p["d2"]})\n'
        f'result = result.edges("|Z").fillet({p["r"]})\n'
    )


def _hard_plate_instruction(p: Dict[str, Any], style: str) -> str:
    L, W, T = _fmt(p["L"]), _fmt(p["W"]), _fmt(p["T"])
    px, py = _fmt(p["px"]), _fmt(p["py"])
    d1, d2 = _fmt(p["d1"]), _fmt(p["d2"])
    pw, pd, depth, r = _fmt(p["pw"]), _fmt(p["pd"]), _fmt(p["depth"]), _fmt(p["r"])
    if style == "terse":
        return (
            f"Plate {L} x {W} x {T} mm. Two D{d1} holes at (+-{px}, -{py}), "
            f"pocket {pw} x {pd} x {depth} deep, one D{d2} hole at (0, {py}), vertical fillet R{r}."
        )
    if style == "standard":
        return (
            f"Create a {L} x {W} x {T} mm block centred at the origin. Drill two {d1} mm through "
            f"holes at (+-{px}, -{py}) mm, cut a centred rectangular pocket {pw} mm (X) by {pd} mm "
            f"(Y) and {depth} mm deep, drill one {d2} mm through hole at (0, {py}) mm, then fillet "
            f"the four vertical edges with radius {r} mm."
        )
    return (
        f"A support plate {L} mm by {W} mm by {T} mm is centred at the origin. Two locating holes "
        f"of {d1} mm diameter sit at x = +-{px} mm and y = -{py} mm. A centred recess {pw} x {pd} mm "
        f"is milled {depth} mm deep into the top face. A single {d2} mm hole is drilled at x = 0, "
        f"y = {py} mm. All four vertical edges are rounded to {r} mm. Envelope {L} x {W} x {T} mm."
    )


def _hard_housing_params(rng: random.Random) -> Dict[str, Any]:
    L = rng.choice(range(90, 131, 10))
    W = rng.choice(range(60, 91, 10))
    T = rng.choice(range(16, 27, 2))
    return {
        "L": L, "W": W, "T": T,
        "pw": rng.choice(range(int(L * 0.5), int(L * 0.7), 5)),
        "pd": rng.choice(range(int(W * 0.5), int(W * 0.7), 5)),
        "depth": rng.choice((6, 8, 10)),
        "d": rng.choice((4, 5, 6)),
        "px": rng.choice(range(int(L * 0.35), int(L * 0.45), 4)),
        "py": rng.choice(range(int(W * 0.3), int(W * 0.42), 4)),
        "r": rng.choice((3, 4)),
    }


def _hard_housing_program(p: Dict[str, Any]) -> str:
    return (
        'import cadquery as cq\n\n'
        f'result = cq.Workplane("XY").box({p["L"]}, {p["W"]}, {p["T"]})\n'
        f'result = result.faces(">Z").workplane().rect({p["pw"]}, {p["pd"]}).cutBlind(-{p["depth"]})\n'
        f'result = result.faces(">Z").workplane().pushPoints([(-{p["px"]}, -{p["py"]}), ({p["px"]}, -{p["py"]}), '
        f'({p["px"]}, {p["py"]}), (-{p["px"]}, {p["py"]})]).hole({p["d"]})\n'
        f'result = result.edges("|Z").fillet({p["r"]})\n'
    )


def _hard_housing_instruction(p: Dict[str, Any], style: str) -> str:
    L, W, T = _fmt(p["L"]), _fmt(p["W"]), _fmt(p["T"])
    pw, pd, depth = _fmt(p["pw"]), _fmt(p["pd"]), _fmt(p["depth"])
    d, px, py, r = _fmt(p["d"]), _fmt(p["px"]), _fmt(p["py"]), _fmt(p["r"])
    if style == "terse":
        return (
            f"Housing {L} x {W} x {T} mm, pocket {pw} x {pd} x {depth} deep, "
            f"4 x D{d} holes at (+-{px}, +-{py}), vertical fillet R{r}."
        )
    if style == "standard":
        return (
            f"Create a {L} x {W} x {T} mm block centred at the origin, cut a centred pocket "
            f"{pw} mm by {pd} mm and {depth} mm deep into the top face, drill four {d} mm through "
            f"holes at (+-{px}, +-{py}) mm, then fillet the four vertical edges with radius {r} mm."
        )
    return (
        f"An electronics housing {L} mm by {W} mm by {T} mm is centred at the origin. Its cavity "
        f"is a centred pocket {pw} x {pd} mm, {depth} mm deep. Four mounting holes, {d} mm in "
        f"diameter, pass through at (+-{px}, +-{py}) mm. The upright edges are rounded to {r} mm. "
        f"Overall envelope {L} x {W} x {T} mm."
    )




FAMILIES: Dict[str, Tuple[Callable[[random.Random], Dict[str, Any]], Callable[[Dict[str, Any]], str], Callable[[Dict[str, Any], str], str], Dict[str, Any]]] = {
    "box": (_box_params, _box_program, _box_instruction, CENTRE),
    "cylinder": (_cylinder_params, _cylinder_program, _cylinder_instruction, BASE),
    "holes": (_holes_params, _holes_program, _holes_instruction, CENTRE),
    "pocket": (_pocket_params, _pocket_program, _pocket_instruction, CENTRE),
    "slot": (_slot_params, _slot_program, _slot_instruction, CENTRE),
    "boss": (_boss_params, _boss_program, _boss_instruction, CENTRE),
    "fillet": (_fillet_params, _fillet_program, _fillet_instruction, CENTRE),
    "chamfer": (_chamfer_params, _chamfer_program, _chamfer_instruction, CENTRE),
    "cylinder_hole": (_cylinder_hole_params, _cylinder_hole_program, _cylinder_hole_instruction, BASE),
}



# ---------------------------------------------------------------------------
# medium difficulty: 2-3 interacting features (target B0 pass rate 20-60%)
# ---------------------------------------------------------------------------
def _med_holes_pocket_params(rng: random.Random) -> Dict[str, Any]:
    L = rng.choice(range(60, 111, 10))
    W = rng.choice(range(40, 81, 10))
    T = rng.choice(range(10, 21, 2))
    depth = rng.choice(range(3, max(4, T - 3), 2))
    d = rng.choice((4, 5, 6))
    px = rng.choice(range(int(L * 0.28), int(L * 0.4), 4))
    py = rng.choice(range(int(W * 0.25), int(W * 0.38), 4))
    return {"L": L, "W": W, "T": T, "depth": depth, "d": d, "px": px, "py": py,
            "pw": rng.choice(range(18, 36, 4)), "pd": rng.choice(range(10, 21, 4))}


def _med_holes_pocket_program(p: Dict[str, Any]) -> str:
    return (
        'import cadquery as cq\n\n'
        f'result = cq.Workplane("XY").box({p["L"]}, {p["W"]}, {p["T"]})\n'
        f'result = result.faces(">Z").workplane().pushPoints([(-{p["px"]}, -{p["py"]}), ({p["px"]}, -{p["py"]})]).hole({p["d"]})\n'
        f'result = result.faces(">Z").workplane().rect({p["pw"]}, {p["pd"]}).cutBlind(-{p["depth"]})\n'
    )


def _med_holes_pocket_instruction(p: Dict[str, Any], style: str) -> str:
    L, W, T = _fmt(p["L"]), _fmt(p["W"]), _fmt(p["T"])
    d, px, py = _fmt(p["d"]), _fmt(p["px"]), _fmt(p["py"])
    pw, pd, depth = _fmt(p["pw"]), _fmt(p["pd"]), _fmt(p["depth"])
    if style == "terse":
        return f"Plate {L} x {W} x {T} mm, 2 x D{d} holes at (+-{px}, -{py}), pocket {pw} x {pd} x {depth}."
    return (
        f"Create a {L} x {W} x {T} mm block centred at the origin, drill two {d} mm through holes "
        f"at (+-{px}, -{py}) mm, then cut a centred pocket {pw} x {pd} mm and {depth} mm deep."
    )


def _med_fillet_holes_params(rng: random.Random) -> Dict[str, Any]:
    L = rng.choice(range(60, 111, 10))
    W = rng.choice(range(40, 81, 10))
    T = rng.choice(range(8, 21, 2))
    r = rng.choice((2, 3))
    d = rng.choice((4, 5, 6))
    px = rng.choice(range(int(L * 0.2), int(L * 0.45), 5))
    py = rng.choice(range(int(W * 0.15), int(W * 0.35), 5))
    return {"L": L, "W": W, "T": T, "r": r, "d": d, "px": px, "py": py}


def _med_fillet_holes_program(p: Dict[str, Any]) -> str:
    return (
        'import cadquery as cq\n\n'
        f'result = cq.Workplane("XY").box({p["L"]}, {p["W"]}, {p["T"]}).edges("|Z").fillet({p["r"]})\n'
        f'result = result.faces(">Z").workplane().pushPoints([(-{p["px"]}, {p["py"]}), ({p["px"]}, -{p["py"]})]).hole({p["d"]})\n'
    )


def _med_fillet_holes_instruction(p: Dict[str, Any], style: str) -> str:
    L, W, T = _fmt(p["L"]), _fmt(p["W"]), _fmt(p["T"])
    r, d, px, py = _fmt(p["r"]), _fmt(p["d"]), _fmt(p["px"]), _fmt(p["py"])
    if style == "terse":
        return f"Block {L} x {W} x {T} mm, vertical fillet R{r}, 2 x D{d} holes at (+-{px}, -+{py})."
    return (
        f"Create a {L} x {W} x {T} mm block centred at the origin, fillet its four vertical edges "
        f"with radius {r} mm, then drill two {d} mm through holes at ({-p['px']}, {py}) and "
        f"({px}, {-p['py']}) mm."
    )


def _med_boss_holes_params(rng: random.Random) -> Dict[str, Any]:
    L = rng.choice(range(70, 111, 10))
    W = rng.choice(range(50, 81, 10))
    T = rng.choice(range(8, 17, 2))
    bd = rng.choice((16, 20, 24))
    bh = rng.choice((4, 6, 8))
    d = rng.choice((4, 5))
    px = rng.choice(range(int(L * 0.3), int(L * 0.42), 5))
    py = rng.choice(range(int(W * 0.25), int(W * 0.38), 5))
    return {"L": L, "W": W, "T": T, "bd": bd, "bh": bh, "d": d, "px": px, "py": py}


def _med_boss_holes_program(p: Dict[str, Any]) -> str:
    return (
        'import cadquery as cq\n\n'
        f'result = cq.Workplane("XY").box({p["L"]}, {p["W"]}, {p["T"]})\n'
        f'result = result.faces(">Z").workplane().circle({p["bd"] / 2:g}).extrude({p["bh"]})\n'
        f'result = result.faces(">Z").workplane().pushPoints([(-{p["px"]}, {p["py"]}), ({p["px"]}, -{p["py"]})]).hole({p["d"]})\n'
    )


def _med_boss_holes_instruction(p: Dict[str, Any], style: str) -> str:
    L, W, T = _fmt(p["L"]), _fmt(p["W"]), _fmt(p["T"])
    bd, bh, d = _fmt(p["bd"]), _fmt(p["bh"]), _fmt(p["d"])
    px, py = _fmt(p["px"]), _fmt(p["py"])
    total = _fmt(p["T"] + p["bh"])
    if style == "terse":
        return (f"Plate {L} x {W} x {T} mm, boss D{bd} x {bh} (total {total}), "
                f"2 x D{d} holes at (+-{px}, -+{py}).")
    return (
        f"Create a {L} x {W} x {T} mm block centred at the origin, add a {bd} mm diameter boss "
        f"{bh} mm tall on the top face (overall height {total} mm), then drill two {d} mm through "
        f"holes at ({-p['px']}, {py}) and ({px}, {-p['py']}) mm."
    )


def _med_slot_holes_params(rng: random.Random) -> Dict[str, Any]:
    L = rng.choice(range(70, 121, 10))
    W = rng.choice(range(45, 81, 10))
    T = rng.choice(range(8, 17, 2))
    width = rng.choice((6, 8, 10))
    length = rng.choice(range(24, int(L * 0.55), 6))
    d = rng.choice((4, 5))
    px = rng.choice(range(int(L * 0.25), int(L * 0.4), 5))
    py = rng.choice(range(int(W * 0.22), int(W * 0.35), 5))
    return {"L": L, "W": W, "T": T, "width": width, "length": length, "d": d, "px": px, "py": py}


def _med_slot_holes_program(p: Dict[str, Any]) -> str:
    return (
        'import cadquery as cq\n\n'
        f'result = cq.Workplane("XY").box({p["L"]}, {p["W"]}, {p["T"]})\n'
        f'result = result.faces(">Z").workplane().slot2D({p["length"]}, {p["width"]}).cutThruAll()\n'
        f'result = result.faces(">Z").workplane().pushPoints([(-{p["px"]}, {p["py"]}), ({p["px"]}, -{p["py"]})]).hole({p["d"]})\n'
    )


def _med_slot_holes_instruction(p: Dict[str, Any], style: str) -> str:
    L, W, T = _fmt(p["L"]), _fmt(p["W"]), _fmt(p["T"])
    width, length, d = _fmt(p["width"]), _fmt(p["length"]), _fmt(p["d"])
    px, py = _fmt(p["px"]), _fmt(p["py"])
    if style == "terse":
        return (f"Plate {L} x {W} x {T} mm, through slot {length} x {width} along X, "
                f"2 x D{d} holes at (+-{px}, -+{py}).")
    return (
        f"Create a {L} x {W} x {T} mm block centred at the origin, cut a {length} x {width} mm slot "
        f"through the full thickness along X, then drill two {d} mm through holes at "
        f"({-p['px']}, {py}) and ({px}, {-p['py']}) mm."
    )


MEDIUM_FAMILIES = (
    ("med_holes_pocket", _med_holes_pocket_params, _med_holes_pocket_program, _med_holes_pocket_instruction),
    ("med_fillet_holes", _med_fillet_holes_params, _med_fillet_holes_program, _med_fillet_holes_instruction),
    ("med_boss_holes", _med_boss_holes_params, _med_boss_holes_program, _med_boss_holes_instruction),
    ("med_slot_holes", _med_slot_holes_params, _med_slot_holes_program, _med_slot_holes_instruction),
)

FAMILIES["hard_plate"] = (_hard_plate_params, _hard_plate_program, _hard_plate_instruction, CENTRE)
FAMILIES["hard_housing"] = (_hard_housing_params, _hard_housing_program, _hard_housing_instruction, CENTRE)
for _name, _params, _program, _instruction in MEDIUM_FAMILIES:
    FAMILIES[_name] = (_params, _program, _instruction, CENTRE)


def sample_parameters(family: str, rng: random.Random) -> Dict[str, Any]:
    return FAMILIES[family][0](rng)


def build_program(family: str, params: Dict[str, Any]) -> str:
    return FAMILIES[family][1](params)


def build_instruction(family: str, params: Dict[str, Any], style: str) -> str:
    return FAMILIES[family][2](params, style)


def build_task(
    *,
    family: str,
    params: Dict[str, Any],
    style: str,
    task_id: str,
    split: str,
    seed: int,
) -> Dict[str, Any]:
    """Execute the reference program once and derive the grading constraints."""
    program = build_program(family, params)
    violations = check_program_source(program)
    if violations:
        raise ValueError(f"{task_id}: generated program violates policy: {violations}")

    namespace: Dict[str, Any] = {"__name__": "__generated_reference__"}
    exec(compile(program, f"{task_id}.py", "exec"), namespace)  # noqa: S102 - our own template
    workplane = namespace.get("result")
    if workplane is None:
        raise ValueError(f"{task_id}: generated program did not set 'result'")

    report = inspect_workplane(workplane)
    shape = report["shape"]
    if shape["is_null"] or not shape["is_valid"]:
        raise ValueError(f"{task_id}: generated geometry is null or invalid")

    derived = derive_constraints_from_report(report)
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
        "instruction": build_instruction(family, params, style),
        "units": "mm",
        "coordinate_system": FAMILIES[family][3],
        "constraints": constraints,
        "tolerances": {"length": 0.01, "volume_rel": 0.001},
        "output_format": "step",
        "metadata": {
            "family": family,
            "difficulty": "generated",
            "tags": [family, style],
            "split": split,
            "source": "programmatic_generator",
            "license": "CC0-1.0",
            "instruction_style": style,
            "generator_seed": seed,
            "generator_params": params,
            "constraints_derived": sorted(derived),
            "ground_truth_method": (
                f"cadquery {cq.__version__} / OCP kernel: generated reference program "
                "executed and measured; constraints derived by cadkit.features"
            ),
        },
    }


def _split_for(index: int, total: int) -> str:
    """Deterministic 70/15/15 split by position."""
    train_end = int(total * 0.7)
    val_end = int(total * 0.85)
    if index < train_end:
        return "train"
    if index < val_end:
        return "val"
    return "test"


def generate(
    count: int,
    seed: int,
    styles: List[str],
    families: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    rng = random.Random(seed)
    selected = sorted(families) if families else sorted(FAMILIES)
    unknown = [name for name in selected if name not in FAMILIES]
    if unknown:
        raise KeyError(f"unknown families: {unknown}; known: {sorted(FAMILIES)}")
    families = selected
    tasks: List[Dict[str, Any]] = []
    seen: set = set()

    attempt = 0
    while len(tasks) < count and attempt < count * 20:
        attempt += 1
        family = families[attempt % len(families)]
        params = sample_parameters(family, rng)
        key = (family, json.dumps(params, sort_keys=True))
        if key in seen:
            continue
        style = styles[len(tasks) % len(styles)]
        task_id = f"gen-{family}-{len(tasks):04d}"
        try:
            task = build_task(
                family=family, params=params, style=style,
                task_id=task_id, split=_split_for(len(tasks), count), seed=seed,
            )
        except Exception as exc:  # keep generating, report the skip
            print(f"  skip {task_id}: {type(exc).__name__}: {exc}")
            continue
        seen.add(key)
        tasks.append(task)

    return tasks


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate CAD tasks programmatically")
    parser.add_argument("--out", default=str(REPO_ROOT / "data" / "curated"))
    parser.add_argument("--name", default="generated")
    parser.add_argument("--count", type=int, default=200)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--styles", default="standard,terse,verbose")
    parser.add_argument("--families", default="",
                        help="comma-separated subset of families (default: all)")
    args = parser.parse_args()

    styles = [style.strip() for style in args.styles.split(",") if style.strip()]
    families = [name.strip() for name in args.families.split(",") if name.strip()]
    tasks = generate(args.count, args.seed, styles, families or None)

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    by_split: Dict[str, List[Dict[str, Any]]] = {"train": [], "val": [], "test": []}
    for task in tasks:
        by_split[task["metadata"]["split"]].append(task)

    paths = {}
    for split, items in by_split.items():
        path = out_dir / f"{args.name}_{split}.jsonl"
        path.write_text(
            "\n".join(json.dumps(task, ensure_ascii=False, sort_keys=True) for task in items) + "\n",
            encoding="utf-8",
        )
        paths[split] = str(path)

    config = {
        args.name: {
            "train_data": paths["train"],
            "val_data": paths["val"],
            "test_data": paths["test"],
        }
    }
    config_path = out_dir / f"{args.name}_config.json"
    config_path.write_text(json.dumps(config, indent=2), encoding="utf-8")

    families = {}
    for task in tasks:
        families[task["metadata"]["family"]] = families.get(task["metadata"]["family"], 0) + 1
    print(f"\ngenerated {len(tasks)} tasks: train {len(by_split['train'])} / "
          f"val {len(by_split['val'])} / test {len(by_split['test'])}")
    print("families:", json.dumps(families, sort_keys=True))
    print("config:", config_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
