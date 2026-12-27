import pint
u = pint.UnitRegistry()
dt = 0.02 * u.s
update = bool(dt > 5 * u.ms)
print("correct" if update == True else "WRONG", update)
