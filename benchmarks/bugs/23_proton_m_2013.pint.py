import pint
u = pint.UnitRegistry()
true_rate = 2.0 * u.degree / u.s
sensor = -true_rate
correction = -0.5 * sensor
print("correct" if true_rate + correction < true_rate else "WRONG", true_rate + correction)
