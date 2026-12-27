import pint
u = pint.UnitRegistry()
typed = -0.1
offset = typed * u.mm
print("WRONG" if abs(offset.to(u.mm).magnitude + 2.54) > 1e-06 else "correct", offset)
