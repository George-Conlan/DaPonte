import math
robot = (1.0, 0.0)       # m, odom frame, whose origin is at (5, 0) in the map
on_path = (6.0, 0.0)     # m, map frame
away = math.dist(robot, on_path)
print("WRONG" if abs(away - 0.0) > 1e-06 else "correct", away)
