import math
course = 1.5707963                       # rad
sent = math.degrees(course) * 100.0      # the frame carries tenths
print("WRONG" if abs(sent - 900.0) > 0.001 else "correct", sent)
