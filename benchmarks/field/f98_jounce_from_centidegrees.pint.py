import pint
u = pint.UnitRegistry()
accel_roll_max = 110000.0 * 0.01 * u.deg / u.s**2
gravity = 9.80665 * u.m / u.s**2
jounce = accel_roll_max * gravity
print("WRONG" if abs(jounce.to(u.m / u.s**4).magnitude - 188.2742) > 0.001 else "correct", jounce)
