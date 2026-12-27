count = 84
poles = 28
speed = count * poles      # rpm
print("WRONG" if abs(speed - 600.0) > 1e-06 else "correct", speed)
