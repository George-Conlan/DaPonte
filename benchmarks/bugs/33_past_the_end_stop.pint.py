import pint
u = pint.UnitRegistry()
SHOULDER_MAX = 90 * u.degree      # from the drawing; nothing below reads it
from math import cos
def reach(joints, lengths):
    total, x = 0 * u.degree, 0 * u.mm
    for angle, length in zip(joints, lengths):
        total += angle
        x += length * cos(total.to(u.rad).magnitude)
    return x
x = reach([100 * u.degree, 0 * u.degree], [180.0 * u.mm, 140.0 * u.mm])
print("WRONG", x)
