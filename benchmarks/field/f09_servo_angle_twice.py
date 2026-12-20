import math
x, y = 0.5, 0.2
servo = math.atan(y / x) * 180.0 / math.pi   # published where radians are expected
print("WRONG" if abs(servo - math.radians(21.80141)) > 1e-4 else "correct", servo)
