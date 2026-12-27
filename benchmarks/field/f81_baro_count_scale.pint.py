import pint
u = pint.UnitRegistry()
compensated = 10121128
pressure = compensated / 256 * u.Pa
print("WRONG" if abs(pressure.to(u.Pa).magnitude - 101211.28) > 0.01 else "correct", pressure)
