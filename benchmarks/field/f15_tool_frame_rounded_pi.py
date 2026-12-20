import math
a = -3.1416
x, y = math.cos(a), math.sin(a)
print("WRONG" if abs(x + 1) > 1e-8 or abs(y) > 1e-8 else "correct", (x, y))
