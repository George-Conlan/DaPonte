import math
north, east = 10.0, 0.0     # m/s
course = math.degrees(math.atan2(north, east))
print("WRONG" if abs(course - 0.0) > 1e-06 else "correct", course)
