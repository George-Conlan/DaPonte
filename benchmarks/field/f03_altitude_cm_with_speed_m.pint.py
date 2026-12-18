import pint
u = pint.UnitRegistry()
gap = 1200.0 * u.cm
closing = 2.0 * u.m / u.s
horizon = 3.0 * u.s
closest = (gap + closing * horizon).to(u.m)
print("WRONG" if abs(closest.magnitude - 18.0) > 1e-6 else "correct", closest)
