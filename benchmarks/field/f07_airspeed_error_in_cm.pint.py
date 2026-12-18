import pint
u = pint.UnitRegistry()
error = 150.0 * u.cm / u.s
sent = error.to(u.m / u.s).magnitude
print("WRONG" if abs(sent - 1.5) > 1e-6 else "correct", sent)
