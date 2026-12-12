def average_speed(distance_m, duration_s):
    return distance_m / duration_s

v = average_speed(2, 0.3)        # swapped; intended 0.15 m/s
print("WRONG" if abs(v - 0.15) > 1e-9 else "correct", v)
