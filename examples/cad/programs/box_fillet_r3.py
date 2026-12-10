import cadquery as cq

# 60 x 40 x 10 block centred at the origin
result = cq.Workplane("XY").box(60, 40, 10)

# 3 mm fillet on the four vertical edges only
result = result.edges("|Z").fillet(3)
