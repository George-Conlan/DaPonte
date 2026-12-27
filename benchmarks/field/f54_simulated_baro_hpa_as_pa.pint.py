import pint
u = pint.UnitRegistry()
abs_pressure = 1013.25 * u.hPa
stored = abs_pressure.to(u.Pa).magnitude
print("WRONG" if abs(stored - 101325.0) > 1e-06 else "correct", stored)
