import pint
u = pint.UnitRegistry()
pos_target = 1500.0 * u.cm
logged = pos_target.to(u.m).magnitude
print("WRONG" if abs(logged - 15.0) > 1e-06 else "correct", logged)
