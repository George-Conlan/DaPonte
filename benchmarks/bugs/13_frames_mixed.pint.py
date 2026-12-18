import numpy as np
import pint
u = pint.UnitRegistry()
target = np.array([150.0, 0.0, 120.0]) * u.mm   # mm, base frame
tip = np.array([10.0, 0.0, 0.0]) * u.mm         # mm, tool frame: the tool points straight down, so in the base frame it is (0, 0, -10)
flange_goal = target - tip               # intended (150, 0, 130)
print("WRONG" if np.abs(flange_goal.to(u.mm).magnitude - [150, 0, 130]).max() > 1e-9 else "correct", flange_goal)
