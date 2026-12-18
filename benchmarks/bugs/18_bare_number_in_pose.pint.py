import pint
u = pint.UnitRegistry()
place = [40 * u.deg, 30, -60 * u.deg]               # a list keeps whatever it is given
second = u.Quantity(place[1]).to(u.deg)             # 30 dimensionless taken as 30 radians
print("WRONG" if abs(second.magnitude - 30) > 1e-9 else "correct", second)
