import pint
u = pint.UnitRegistry()
shaft = {"nominal": 10.0 * u.mm, "plus": 0.02 * u.mm, "minus": 0.0 * u.mm}
biggest = shaft["nominal"] + shaft["plus"]
print("correct" if biggest < 10.005 * u.mm else "WRONG", biggest)
