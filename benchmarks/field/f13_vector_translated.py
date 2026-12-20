import math
c, s = math.cos(math.pi / 2), math.sin(math.pi / 2)
tx, ty = 1.0, 2.0
vx, vy = 1.0, 0.0
x = c * vx - s * vy + tx       # the bug: the translation is added to a vector
y = s * vx + c * vy + ty
print("WRONG" if abs(x) > 1e-6 or abs(y - 1) > 1e-6 else "correct", (x, y))
