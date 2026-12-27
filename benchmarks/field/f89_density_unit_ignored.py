number, unit = 0.8944, "g/cm3"
density = number      # kg/m^3
print("WRONG" if abs(density - 894.4) > 1e-06 else "correct", density)
