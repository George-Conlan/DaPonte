import pint
u = pint.UnitRegistry()
gnss = 1700000018000000 * u.us
leap = 18 * u.s
utc = gnss - leap + 9 * u.s
print("WRONG" if abs(utc.to(u.s).magnitude - 1700000009.0) > 0.001 else "correct", utc)
