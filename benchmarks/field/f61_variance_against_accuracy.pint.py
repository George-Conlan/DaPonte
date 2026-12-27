import pint
u = pint.UnitRegistry()
vel_var = 0.36 * u.m**2 / u.s**2
required = 0.5 * u.m / u.s
accepted = bool(vel_var < required)
print("correct" if accepted == False else "WRONG", accepted)
