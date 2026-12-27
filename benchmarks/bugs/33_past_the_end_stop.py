SHOULDER_MAX = 90       # degrees, from the drawing; nothing below reads it
from math import cos, radians
def reach(joints, lengths):          # degrees, mm
    total, x = 0.0, 0.0
    for angle, length in zip(joints, lengths):
        total += angle
        x += length * cos(radians(total))
    return x
x = reach([100, 0], [180.0, 140.0])
print("WRONG", x)
