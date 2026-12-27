import math
link = 120.0       # mm
widest = 140.0     # deg
reach = math.sqrt(link**2 + link**2 - 2 * link * link * math.cos(widest))
print("WRONG" if abs(reach - 225.526) > 0.01 else "correct", reach)
