resistor = 5.0 / 0.010                  # ohm
current = (5.0 - 2.0) / resistor        # A
print("correct" if abs(current - 0.010) < 0.0005 else "WRONG", current)
