import pint
u = pint.UnitRegistry()
from math import exp, pi
RATE = 100.0 * u.Hz
a = 1 - exp(-(2 * pi * 5.0 * u.Hz / RATE).to("").magnitude)
actual_rate = 400.0 * u.Hz
cutoff = a * actual_rate / (2 * pi)
print("correct" if cutoff < 7 * u.Hz else "WRONG", cutoff, "instead of 5")
