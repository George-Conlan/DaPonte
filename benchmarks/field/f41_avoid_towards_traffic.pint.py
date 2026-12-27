import pint
u = pint.UnitRegistry()
velocity_neu_z = 2.5 * u.m / u.s
commanded = velocity_neu_z
print("WRONG" if abs(commanded.to(u.m / u.s).magnitude + 2.5) > 1e-06 else "correct", commanded)
