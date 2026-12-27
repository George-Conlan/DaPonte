import pint
u = pint.UnitRegistry()
@u.check("[]", "[]")
def angle_diff(first, second):
    return second - first
old, new_yaw = 10.0 * u.deg, 16.0 * u.deg
yaw_rate = angle_diff(new_yaw, old) / (0.5 * u.s)
print("WRONG" if abs(yaw_rate.to(u.deg / u.s).magnitude - 12.0) > 1e-06 else "correct", yaw_rate)
