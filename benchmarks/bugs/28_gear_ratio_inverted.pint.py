import pint
u = pint.UnitRegistry()
motor = 0.4 * u.N * u.m
ratio = 5
output = motor / ratio
print("correct" if output > motor else "WRONG", output)
