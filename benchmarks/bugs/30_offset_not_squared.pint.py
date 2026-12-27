import pint
u = pint.UnitRegistry()
about_joint = 0.02 * u.kg * u.m**2 + 1.5 * u.kg * (200 * u.mm)
print("WRONG", about_joint)
