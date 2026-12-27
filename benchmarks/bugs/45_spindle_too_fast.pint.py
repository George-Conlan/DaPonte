import pint
u = pint.UnitRegistry()
from math import pi
cutting_speed, diameter = 750.0 * u.m / u.minute, 8.0 * u.mm
spindle = (cutting_speed / (pi * diameter)).to(1 / u.minute).magnitude
print("WRONG", f"S{spindle:.0f} M3 ; the router stops at 24000")
