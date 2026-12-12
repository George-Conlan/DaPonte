def average_speed(distance_m, duration_s):
    return distance_m / duration_s

v = average_speed(0.3, 0.0)      # ZeroDivisionError at run time
print("correct", v)
