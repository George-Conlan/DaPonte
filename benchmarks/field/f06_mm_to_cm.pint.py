import pint
u = pint.UnitRegistry()
reported = 152400 * u.mm
alt = reported.to(u.cm)
print("WRONG" if abs(alt.magnitude - 15240) > 1e-6 else "correct", alt)
