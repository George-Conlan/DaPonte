import pint
u = pint.UnitRegistry()

@u.check("[length]", "[time]")
def average_speed(distance, duration):
    return distance / duration

v = average_speed(2 * u.s, 300 * u.mm)     # swapped
print("WRONG" if abs(v.to(u.m / u.s).magnitude - 0.15) > 1e-9 else "correct", v)
