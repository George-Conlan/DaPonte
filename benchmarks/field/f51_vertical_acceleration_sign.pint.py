import pint
u = pint.UnitRegistry()
before, now = 1.0 * u.m / u.s, 2.0 * u.m / u.s
dt = 0.5 * u.s
acceleration = ((-now) - (-before)) / dt
print("WRONG" if abs(acceleration.to(u.m / u.s**2).magnitude - 2.0) > 1e-06 else "correct", acceleration)
