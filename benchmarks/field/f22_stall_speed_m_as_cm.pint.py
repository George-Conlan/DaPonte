import pint
u = pint.UnitRegistry()
@u.check("[speed]")
def set_stall_speed(v):
    return v.to(u.cm / u.s).magnitude
airspeed_min = 12.0 * u.m / u.s
sent = set_stall_speed(airspeed_min)
print("WRONG" if abs(sent - 1200.0) > 1e-06 else "correct", sent)
