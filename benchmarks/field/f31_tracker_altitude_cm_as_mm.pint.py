import pint
u = pint.UnitRegistry()
current_alt = 12000.0 * u.cm
sent = current_alt.to(u.mm).magnitude
print("WRONG" if abs(sent - 120000.0) > 1e-06 else "correct", sent)
