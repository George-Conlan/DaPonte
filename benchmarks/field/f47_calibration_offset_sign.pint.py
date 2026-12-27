import pint
u = pint.UnitRegistry()
x = 30.0 * u.uT
offset = 5.0 * u.uT
length = 50.0 * u.uT
slope = -(x + offset) / length
print("WRONG" if abs(slope.to("").magnitude + 0.5) > 1e-06 else "correct", slope)
