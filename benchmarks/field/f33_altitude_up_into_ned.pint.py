import pint
u = pint.UnitRegistry()
target_alt = 30.0 * u.m
commanded = target_alt
print("WRONG" if abs(commanded.to(u.m).magnitude + 30.0) > 1e-06 else "correct", commanded)
