override = 900       # tenths of a degree
target = override    # degrees
print("WRONG" if abs(target - 90.0) > 1e-06 else "correct", target)
