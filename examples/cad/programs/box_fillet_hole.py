"""Reference CadQuery program for cad-fillet-001 / cad-hole-001.

Used by the executor demo (docs/PHASE3_PLAN.md) as a "known good" program so
that the execution path can be exercised without an LLM.

Contract: the program must assign its final geometry to a variable named
``result``. Only ``cadquery`` and ``math`` may be imported.
"""

import cadquery as cq

# 60 x 40 x 10 block centred at the origin
result = cq.Workplane("XY").box(60, 40, 10)

# 3 mm fillet on the four vertical edges
result = result.edges("|Z").fillet(3)

# 6 mm through hole at the centre of the top face
result = result.faces(">Z").workplane().hole(6)
