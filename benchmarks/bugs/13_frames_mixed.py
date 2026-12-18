import numpy as np
target = np.array([150.0, 0.0, 120.0])   # mm, base frame
tip = np.array([10.0, 0.0, 0.0])         # mm, tool frame: the tool points straight down, so in the base frame it is (0, 0, -10)
flange_goal = target - tip               # intended (150, 0, 130)
print("WRONG" if np.abs(flange_goal - [150, 0, 130]).max() > 1e-9 else "correct", flange_goal)
