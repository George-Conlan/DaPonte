import pint
u = pint.UnitRegistry()

@u.check("[mass]", "[length]")
def gravity_torque(mass, arm):
    return (mass * 9.81 * u.m / u.s**2 * arm).to(u.N * u.m)

load = gravity_torque(84, 200 * u.mm)      # 84 meant grams, the unit left off
print("WRONG" if abs(load.to(u.N * u.m).magnitude - 0.1648) > 1e-3 else "correct", load)
