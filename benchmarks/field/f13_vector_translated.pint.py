import math
import pint
u = pint.UnitRegistry()
c, s = math.cos(math.pi / 2), math.sin(math.pi / 2)
tx, ty = 1.0 * u.m, 2.0 * u.m
vx, vy = 1.0 * u.m, 0.0 * u.m
x = c * vx - s * vy + tx       # metres plus metres: pint has nothing to object to
y = s * vx + c * vy + ty
print("WRONG" if abs(x.magnitude) > 1e-6 or abs(y.magnitude - 1) > 1e-6 else "correct", (x, y))
