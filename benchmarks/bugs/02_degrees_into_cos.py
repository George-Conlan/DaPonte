import math
shoulder = 30                     # degrees
tip_x = 160 * math.cos(shoulder)  # intended: 160 * cos(30 deg) = 138.56
print("WRONG" if abs(tip_x - 138.564) > 0.01 else "correct", tip_x)
