import pint
u = pint.UnitRegistry()

@u.check("[energy]")                       # torque and energy share N*m: the closest pint can say
def under_limit(load):
    return load < 0.5 * u.N * u.m

work = 0.3 * u.J                           # energy, not torque
ok = under_limit(work)                     # accepted: J and N*m are the same dimension to pint
print("WRONG", "energy accepted as torque:", ok)
