import numpy as np
import pint
u = pint.UnitRegistry()
shoulder = 30                              # degrees, but the unit was left off
tip_x = 160 * u.mm * np.cos(shoulder)      # a bare number is radians to numpy
print("WRONG" if abs(tip_x.to(u.mm).magnitude - 138.564) > 0.01 else "correct", tip_x)
