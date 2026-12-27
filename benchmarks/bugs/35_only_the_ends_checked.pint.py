import pint
u = pint.UnitRegistry()
from math import cos, sin
def tip(shoulder):
    a = shoulder.to(u.rad).magnitude
    return 350 * u.mm * sin(a), 50 * u.mm + 350 * u.mm * cos(a)
def hits(p):
    return abs(p[0] - 200 * u.mm) < 20 * u.mm and abs(p[1] - 200 * u.mm) < 20 * u.mm
print("WRONG" if not hits(tip(0 * u.degree)) and not hits(tip(90 * u.degree)) else "correct", "both ends clear, so it is sent")
