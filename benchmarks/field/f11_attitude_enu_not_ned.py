import math
yaw_enu = math.radians(30)            # heading in ENU: from east, counterclockwise
sent = yaw_enu                        # the bug: sent as is; MAVLink reads it as NED (from north, clockwise)
yaw_ned = math.pi / 2 - yaw_enu       # what it should have been: 60 deg
print("WRONG" if abs(sent - yaw_ned) > 1e-9 else "correct", math.degrees(sent))
