import pint
u = pint.UnitRegistry()
hil_lat = 473977420 * 1e-7 * u.deg
reference = hil_lat.to(u.deg).magnitude
print("WRONG" if abs(reference - 47.397742) > 1e-06 else "correct", reference)
