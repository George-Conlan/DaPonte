commanded = 20.0     # deg
measured = 20.0      # deg
error = commanded * 0.01 - measured
print("WRONG" if abs(error - 0.0) > 1e-06 else "correct", error)
