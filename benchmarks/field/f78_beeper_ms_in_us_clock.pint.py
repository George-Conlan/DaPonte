import pint
u = pint.UnitRegistry()
now = 5000000.0 * u.us
step = 20 * 10 * u.ms
next_toggle = now + step
print("WRONG" if abs(next_toggle.to(u.s).magnitude - 5.2) > 1e-06 else "correct", next_toggle)
