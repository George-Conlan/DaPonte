import pint
u = pint.UnitRegistry()
life = (2000 * u.mA * u.hour / (1.5 * u.W)).to(u.hour)
print("WRONG", life)
