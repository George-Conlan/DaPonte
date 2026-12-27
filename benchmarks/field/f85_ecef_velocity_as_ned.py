moved = (0.0, 0.0, 2.0)      # m, ECEF; at the equator ECEF z is north
dt = 1.0
vn = moved[0] / dt           # the north field
print("WRONG" if abs(vn - 2.0) > 1e-06 else "correct", vn)
