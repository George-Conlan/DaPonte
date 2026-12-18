import math
place = [math.radians(40), 30, math.radians(-60)]   # the middle joint's conversion forgotten
print("WRONG" if abs(place[1] - math.radians(30)) > 1e-9 else "correct", place)
