import pint
u = pint.UnitRegistry()
distance_upward = 250.0 * u.cm
upward = distance_upward.to(u.m)
print("WRONG" if abs(upward.to(u.m).magnitude - 2.5) > 1e-06 else "correct", upward)
