import pint
u = pint.UnitRegistry()
pos = 12.0 * u.m
vel = 2.0 * u.m / u.s
horizon = 3.0 * u.s
closest = pos if (pos >= 0 * u.m and vel >= 0 * u.m / u.s) else abs(pos - vel * horizon)
print("WRONG" if abs(closest.to(u.m).magnitude - 6.0) > 1e-9 else "correct", closest)
