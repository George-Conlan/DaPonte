import pint
u = pint.UnitRegistry()
course = 9000 * 0.01 * u.deg
sent = (course / (0.1 * u.deg)).to("").magnitude
print("WRONG" if abs(sent - 900.0) > 1e-06 else "correct", sent)
