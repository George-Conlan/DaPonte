import pint
u = pint.UnitRegistry()
cold, hot = u.Quantity(20.0, u.degC), u.Quantity(80.0, u.degC)
pressure = 300.0 * u.kPa * (hot / cold)
print("correct" if abs(pressure.to(u.kPa).magnitude - 361.4) < 0.1 else "WRONG", pressure)
