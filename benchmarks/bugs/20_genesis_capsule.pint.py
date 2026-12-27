import pint
u = pint.UnitRegistry()
@u.check("[acceleration]")
def parachute(braking):
    return braking > 3 * u.standard_gravity
switch_reads = -300.0 * u.m / u.s**2
print("correct" if parachute(switch_reads) else "WRONG", "parachute stays shut")
