import pint
u = pint.UnitRegistry()
from math import pi
length, width, r = 30.0 * u.mm, 12.0 * u.mm, 7.0 * u.mm
area = length * width - (4 - pi) * r**2
print("WRONG", area, "for a shape that cannot exist")
