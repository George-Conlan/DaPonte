import pint
u = pint.UnitRegistry()
pressure = 100130.0 * u.Pa
median = 100000.0 * u.Pa
offset = pressure - median
print("WRONG" if abs(offset.to(u.Pa).magnitude - 130.0) > 1e-06 else "correct", offset)
