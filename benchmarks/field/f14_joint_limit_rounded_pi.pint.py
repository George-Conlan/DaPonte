import math
import pint
u = pint.UnitRegistry()
upper, lower = 3.1416 * u.rad, -3.1416 * u.rad
print("WRONG" if upper > math.pi * u.rad or lower < -math.pi * u.rad else "correct", upper)
