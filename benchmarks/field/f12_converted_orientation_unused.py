import math
orientation = math.radians(30)               # yaw in ENU
converted = math.pi / 2 - orientation        # yaw in NED
sent = orientation                           # the bug: the unconverted value is passed
print("WRONG" if abs(sent - converted) > 1e-9 else "correct", math.degrees(sent))
