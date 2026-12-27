import math
def from_euler(roll):      # rad
    return math.sin(roll)
custom_roll = 90.0         # deg, the parameter
r21 = from_euler(custom_roll)
print("WRONG" if abs(r21 - 1.0) > 1e-06 else "correct", r21)
