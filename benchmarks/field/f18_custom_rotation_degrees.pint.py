import pint
u = pint.UnitRegistry()
import numpy as np
@u.check("[]")
def from_euler(roll):
    return np.sin(roll)
custom_roll = 90.0 * u.deg
r21 = from_euler(custom_roll)
print("WRONG" if abs(r21.to(u("")).magnitude - 1.0) > 1e-06 else "correct", r21)
