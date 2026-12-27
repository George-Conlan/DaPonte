kp = 3.0                                # N*m/rad
target, measured = 0.5236, 0.3491       # rad
push = kp * (measured - target)
print("correct" if push > 0 else "WRONG", push)
