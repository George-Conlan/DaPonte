import pint
u = pint.UnitRegistry()
loc_alt = 58400.0 * u.cm
sent = loc_alt.to(u.mm).magnitude
print("WRONG" if abs(sent - 584000.0) > 1e-06 else "correct", sent)
