import pint
u = pint.UnitRegistry()
import numpy as np
link = 120.0 * u.mm
widest = 140.0 * u.deg
reach = (link**2 + link**2 - 2 * link * link * np.cos(widest)) ** 0.5
print("WRONG" if abs(reach.to(u.mm).magnitude - 225.526) > 0.01 else "correct", reach)
