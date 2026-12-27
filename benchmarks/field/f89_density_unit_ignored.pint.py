import pint
u = pint.UnitRegistry()
number, unit = 0.8944, "g/cm3"
density = number * u.kg / u.m**3
print("WRONG" if abs(density.to(u.kg / u.m**3).magnitude - 894.4) > 1e-06 else "correct", density)
