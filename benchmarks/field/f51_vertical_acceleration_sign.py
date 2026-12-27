before, now = 1.0, 2.0     # m/s, down
dt = 0.5
acceleration = ((-now) - (-before)) / dt    # m/s^2, meant down
print("WRONG" if abs(acceleration - 2.0) > 1e-06 else "correct", acceleration)
