import pint
u = pint.UnitRegistry()
course = 1.5707963 * u.rad
sent = (course / (0.1 * u.deg)).to("").magnitude
print("WRONG" if abs(sent - 900.0) > 0.001 else "correct", sent)
