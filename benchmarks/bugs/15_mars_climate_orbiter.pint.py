import pint
u = pint.UnitRegistry()
impulse = 1.6 * u.lbf * u.s
mass = 338.0 * u.kg
dv = (impulse / mass).to(u.m / u.s)
print("WRONG" if abs(dv.magnitude - 0.021057) > 1e-6 else "correct", dv)
