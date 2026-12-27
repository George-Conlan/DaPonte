import pint
u = pint.UnitRegistry()
from math import acos, degrees
upper, fore, reach = 180.0 * u.mm, 140.0 * u.mm, 400.0 * u.mm
elbow = degrees(acos(((reach**2 - upper**2 - fore**2) / (2 * upper * fore)).to("").magnitude))
print("WRONG", elbow)
