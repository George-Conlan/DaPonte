import pint
u = pint.UnitRegistry()
baro = 101325.0 * u.Pa
sent = baro.to(u.Pa).magnitude
print("WRONG" if abs(sent - 101325.0) > 1e-06 else "correct", sent)
