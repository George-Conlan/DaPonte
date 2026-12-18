import pint
u = pint.UnitRegistry()

@u.check("[]", "1/[time]")                 # pint counts angles as dimensionless
def time_to_turn(angle, speed):
    return (angle / speed).to(u.s)

t = time_to_turn(90 * u.deg, 2 * u.Hz)     # 2 rev/s taken as 2 rad/s
print("WRONG" if abs(t.to(u.s).magnitude - 0.125) > 1e-9 else "correct", t)
