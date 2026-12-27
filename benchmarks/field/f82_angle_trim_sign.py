wanted, attitude, trim = 10.0, 4.0, 1.0    # deg
error = wanted - (attitude + trim)
print("WRONG" if abs(error - 7.0) > 1e-06 else "correct", error)
