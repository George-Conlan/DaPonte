distance_upward = 250          # cm
upward = distance_upward * 1e2 # "m"
print("WRONG" if abs(upward - 2.5) > 1e-06 else "correct", upward)
