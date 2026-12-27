speed_d = 1.5      # m/s, down
packed = speed_d   # read as up
print("WRONG" if abs(packed + 1.5) > 1e-06 else "correct", packed)
