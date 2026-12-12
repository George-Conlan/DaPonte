import math
def time_to_turn(angle_rad, speed_rad_s):
    return angle_rad / speed_rad_s

t = time_to_turn(math.pi / 2, 2)   # 2 rev/s passed as rad/s; intended 0.125 s
print("WRONG" if abs(t - 0.125) > 1e-9 else "correct", t)
