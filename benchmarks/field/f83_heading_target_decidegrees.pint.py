import pint
u = pint.UnitRegistry()
override = 900 * 0.1 * u.deg
target = override.to(u.deg)
print("WRONG" if abs(target.to(u.deg).magnitude - 90.0) > 1e-06 else "correct", target)
