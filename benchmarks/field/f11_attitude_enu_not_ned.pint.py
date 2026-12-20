import pint
u = pint.UnitRegistry()
yaw_enu = 30 * u.deg                  # pint knows units, not frames
sent = yaw_enu
yaw_ned = 90 * u.deg - yaw_enu
print("WRONG" if abs((sent - yaw_ned).to(u.deg).magnitude) > 1e-9 else "correct", sent)
