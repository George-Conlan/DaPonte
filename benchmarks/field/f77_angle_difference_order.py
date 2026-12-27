def angle_diff(first, second):
    return second - first
old, new_yaw = 10.0, 16.0     # deg
yaw_rate = angle_diff(new_yaw, old) / 0.5
print("WRONG" if abs(yaw_rate - 12.0) > 1e-06 else "correct", yaw_rate)
