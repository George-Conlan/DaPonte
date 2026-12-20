import pint
u = pint.UnitRegistry()
orientation = 30 * u.deg
converted = 90 * u.deg - orientation
sent = orientation
print("WRONG" if abs((sent - converted).to(u.deg).magnitude) > 1e-9 else "correct", sent)
