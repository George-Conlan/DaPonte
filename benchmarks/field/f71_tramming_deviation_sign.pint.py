import pint
u = pint.UnitRegistry()
reference = 0.10 * u.mm
corner = 0.25 * u.mm
deviation = reference - corner
print("WRONG" if abs(deviation.to(u.mm).magnitude - 0.15) > 1e-06 else "correct", deviation)
