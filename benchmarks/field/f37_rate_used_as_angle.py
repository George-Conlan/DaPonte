import math
brake_rate = 8.0                  # deg/s
pilot_roll = math.radians(5.0)
braking = pilot_roll < math.radians(2.0 * brake_rate)
print("correct" if braking == False else "WRONG", braking)
