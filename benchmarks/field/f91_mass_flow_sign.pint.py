import pint
u = pint.UnitRegistry()
mass_change = -0.4 * u.kg / u.s
arm = 0.5 * u.m
damping = mass_change * arm**2
print("WRONG" if abs(damping.to(u.kg * u.m**2 / u.s).magnitude - 0.1) > 1e-06 else "correct", damping)
