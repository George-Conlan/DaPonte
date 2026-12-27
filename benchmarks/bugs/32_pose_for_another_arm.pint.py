import pint
u = pint.UnitRegistry()
from math import cos
def reach(joints, lengths):
    total, x = 0 * u.degree, 0 * u.mm
    for angle, length in zip(joints, lengths):
        total += angle
        x += length * cos(total.to(u.rad).magnitude)
    return x
x = reach([10 * u.degree, 20 * u.degree, 30 * u.degree], [180.0 * u.mm, 140.0 * u.mm])
print("WRONG", x, "the third angle was dropped without a word")
