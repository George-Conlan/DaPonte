import pint
u = pint.UnitRegistry()
def sample(t):
    return (0.2 * u.rad / u.s) * t
started = 1700000000.0 * u.s     # pint has no separate type for a clock reading
now = 1700000002.5 * u.s
reset_to = sample(now)
print("WRONG" if abs(reset_to.to(u.rad).magnitude - 0.5) > 1e-6 else "correct", reset_to)
