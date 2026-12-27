import pint
u = pint.UnitRegistry()
abs_pressure = 98000.0 * u.Pa
published = abs_pressure.to(u.Pa).magnitude
print("WRONG" if abs(published - 98000.0) > 1e-06 else "correct", published)
