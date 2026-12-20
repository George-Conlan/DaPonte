import numpy as np
import pint
u = pint.UnitRegistry()
a = -3.1416 * u.rad
x, y = np.cos(a), np.sin(a)
print("WRONG" if abs(x + 1) > 1e-8 or abs(y) > 1e-8 else "correct", (x, y))
