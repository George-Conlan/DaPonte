import pint
u = pint.UnitRegistry()
vcas = 100.0
airspeed = vcas * u.ft / u.s    # the same misreading
print("WRONG" if abs(airspeed.to(u.m / u.s).magnitude - 51.4444) > 0.001 else "correct", airspeed)
