from math import pi
shaft = 8.0                             # mm, diameter
stress = 2000 / (pi * shaft**2)         # MPa
print("correct" if stress > 30 else "WRONG", round(stress, 2))
