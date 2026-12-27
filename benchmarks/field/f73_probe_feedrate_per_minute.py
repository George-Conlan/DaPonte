slowest = 60.0             # mm/min, says the configuration
asked = 1500.0 / 60.0      # mm/s
used = max(asked, slowest) # mm/s
print("WRONG" if abs(used - 25.0) > 1e-06 else "correct", used)
