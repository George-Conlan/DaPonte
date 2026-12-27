import pint
u = pint.UnitRegistry()
from math import cos, sin
def then(first, second):                # (angle, x, y): apply first, then second
    a, x, y = first
    b, u_, v = second
    c, s = cos(b.to(u.rad).magnitude), sin(b.to(u.rad).magnitude)
    return (a + b, c*x - s*y + u_, s*x + c*y + v)
base_from_wrist = (90.0 * u.degree, 200.0 * u.mm, 0.0 * u.mm)
wrist_from_tool = (0.0 * u.degree, 50.0 * u.mm, 0.0 * u.mm)
_, x, y = then(base_from_wrist, wrist_from_tool)
print("correct" if abs(x - 200 * u.mm) < 0.1 * u.mm and abs(y - 50 * u.mm) < 0.1 * u.mm else "WRONG", x, y)
