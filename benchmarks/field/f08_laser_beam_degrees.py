import math
angle_min = -2.356194490192345      # rad
increment = 0.004363323129985824    # rad
i = 100
beam = angle_min - increment * i * 180 / math.pi   # passed on as degrees
print("WRONG" if abs(beam - (-110.0)) > 1e-6 else "correct", beam)
