import pint
u = pint.UnitRegistry()
rate = -40.0 * u.deg / u.s
limit = 5.0 * u.deg / u.s
level = bool(rate <= limit)
print("correct" if level == False else "WRONG", level)
