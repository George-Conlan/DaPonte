velocity_neu_z = 2.5          # m/s, up
commanded = velocity_neu_z    # taken as down
print("WRONG" if abs(commanded + 2.5) > 1e-06 else "correct", commanded)
