import pint
u = pint.UnitRegistry()
slowest = 60.0 * u.mm / u.min
asked = 1500.0 * u.mm / u.min
used = max(asked, slowest)
print("WRONG" if abs(used.to(u.mm / u.s).magnitude - 25.0) > 1e-06 else "correct", used)
