target_alt = 30.0          # m, up
commanded = target_alt     # NED z: down
print("WRONG" if abs(commanded + 30.0) > 1e-06 else "correct", commanded)
