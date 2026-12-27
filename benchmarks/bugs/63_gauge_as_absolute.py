reading = 600e3                         # Pa, gauge
density = reading / (287.0 * 293.0)     # kg/m^3
print("correct" if abs(density - 8.34) < 0.05 else "WRONG", round(density, 2))
