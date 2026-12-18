import pint
u = pint.UnitRegistry()
cleared = 1500.0 * u.m
altitude = 4500.0 * u.ft
too_high = altitude > cleared
print("WRONG" if too_high else "correct", "too high:", too_high)
