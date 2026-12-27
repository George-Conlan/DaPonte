from math import radians
kd = 0.3                                # N*m*s/rad
change = radians(2.0)                   # rad since the last tick
damping = kd * change                   # the 2 ms step is missing
print("WRONG" if abs(damping - 5.236) > 0.01 else "correct", damping)
