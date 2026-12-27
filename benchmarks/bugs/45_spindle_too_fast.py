from math import pi
cutting_speed, diameter = 750.0, 8.0                  # m/min, mm
spindle = cutting_speed * 1000 / (pi * diameter)
print("WRONG", f"S{spindle:.0f} M3 ; the router stops at 24000")
