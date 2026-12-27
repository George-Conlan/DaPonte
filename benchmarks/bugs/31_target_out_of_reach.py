from math import acos, degrees
upper, fore, reach = 180.0, 140.0, 400.0       # mm
elbow = degrees(acos((reach**2 - upper**2 - fore**2) / (2 * upper * fore)))
print("WRONG", elbow)
