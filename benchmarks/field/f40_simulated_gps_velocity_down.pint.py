import pint
u = pint.UnitRegistry()
speed_d = 1.5 * u.m / u.s
packed = speed_d
print("WRONG" if abs(packed.to(u.m / u.s).magnitude + 1.5) > 1e-06 else "correct", packed)
