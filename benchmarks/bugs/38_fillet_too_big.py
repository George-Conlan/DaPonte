from math import pi
length, width, r = 30.0, 12.0, 7.0                    # mm
area = length * width - (4 - pi) * r**2
print("WRONG", round(area, 1), "mm^2 for a shape that cannot exist")
