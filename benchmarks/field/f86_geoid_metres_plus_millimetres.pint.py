import pint
u = pint.UnitRegistry()
altitude = 500.0 * u.m
geoid = -30.0 * u.m
sent = (altitude + geoid).to(u.mm).magnitude
print("WRONG" if abs(sent - 470000.0) > 1e-06 else "correct", sent)
