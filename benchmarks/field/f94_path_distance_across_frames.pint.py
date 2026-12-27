import pint
u = pint.UnitRegistry()
import numpy as np
robot = np.array([1.0, 0.0]) * u.m       # odom, whose origin is at (5, 0) in the map
on_path = np.array([6.0, 0.0]) * u.m     # map
away = np.linalg.norm(robot - on_path)
print("WRONG" if abs(away.to(u.m).magnitude - 0.0) > 1e-06 else "correct", away)
