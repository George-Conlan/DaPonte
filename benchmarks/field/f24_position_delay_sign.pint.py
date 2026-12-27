import pint
u = pint.UnitRegistry()
position = 100.0 * u.m
velocity = 10.0 * u.m / u.s
delay = 0.2 * u.s
now = position - velocity * delay
print("WRONG" if abs(now.to(u.m).magnitude - 102.0) > 1e-06 else "correct", now)
