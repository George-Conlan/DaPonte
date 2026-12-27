import math
max_pitch = 45.0                # deg, the parameter
wanted = math.radians(60.0)
command = math.degrees(min(wanted, max_pitch))
print("WRONG" if abs(command - 45.0) > 1e-06 else "correct", command)
