import pint
u = pint.UnitRegistry()
kd = 0.3 * u.N * u.m * u.s / u.rad
change = 2 * u.degree
damping = (kd * change).to(u.N * u.m)
print("WRONG", damping)
