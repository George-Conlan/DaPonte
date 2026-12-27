import pint
u = pint.UnitRegistry()
reading = 600.0 * u.kPa
density = (reading / (287.0 * u.J / u.kg / u.K * (293.0 * u.K))).to(u.kg / u.m**3)
print("correct" if abs(density.magnitude - 8.34) < 0.05 else "WRONG", density)
