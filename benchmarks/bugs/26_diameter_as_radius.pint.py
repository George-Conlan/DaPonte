import pint
u = pint.UnitRegistry()
from math import pi
shaft = 8.0 * u.mm
stress = (2000 * u.N / (pi * shaft**2)).to(u.MPa)
print("correct" if stress > 30 * u.MPa else "WRONG", stress)
