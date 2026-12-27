import pint
u = pint.UnitRegistry()
@u.check("[]")
def reset_yaw(variance):
    return variance.to(u.rad**2).magnitude
heading_accuracy = 0.1 * u.rad
used = reset_yaw(heading_accuracy)
print("WRONG" if abs(used - 0.01) > 1e-06 else "correct", used)
