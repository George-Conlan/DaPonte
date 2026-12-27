from math import cos, radians
def reach(joints, lengths):          # degrees, mm
    total, x = 0.0, 0.0
    for angle, length in zip(joints, lengths):
        total += angle
        x += length * cos(radians(total))
    return x
x = reach([10, 20, 30], [180.0, 140.0])
print("WRONG", x, "the third angle was dropped without a word")
