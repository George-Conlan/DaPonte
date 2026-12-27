import pint
u = pint.UnitRegistry()
field = 480.0 * u.milligauss
sent = field.to(u.gauss).magnitude
print("WRONG" if abs(sent - 0.48) > 1e-06 else "correct", sent)
