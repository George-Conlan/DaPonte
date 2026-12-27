import pint
u = pint.UnitRegistry()
moved = [0.0, 0.0, 2.0] * u.m
dt = 1.0 * u.s
vn = moved[0] / dt
print("WRONG" if abs(vn.to(u.m / u.s).magnitude - 2.0) > 1e-06 else "correct", vn)
