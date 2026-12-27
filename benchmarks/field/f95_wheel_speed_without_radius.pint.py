import pint
u = pint.UnitRegistry()
@u.check("[length]", "[length]")
def update_from_velocity(left, right):
    return (left + right) / 2
feedback = 10.0 * u.rad / u.s
period = 0.01 * u.s
travelled = update_from_velocity(feedback * period, feedback * period)
print("WRONG" if abs(travelled.to(u.m).magnitude - 0.005) > 1e-06 else "correct", travelled)
