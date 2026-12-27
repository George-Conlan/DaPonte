import pint
u = pint.UnitRegistry()
import numpy as np
north, east = 10.0 * u.m / u.s, 0.0 * u.m / u.s
course = np.arctan2(north, east)
print("WRONG" if abs(course.to(u.deg).magnitude - 0.0) > 1e-06 else "correct", course)
