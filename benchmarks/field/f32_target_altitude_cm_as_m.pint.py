import pint
u = pint.UnitRegistry()
rel_alt = 2500.0 * u.cm
sent = rel_alt.to(u.m).magnitude
print("WRONG" if abs(sent - 25.0) > 1e-06 else "correct", sent)
