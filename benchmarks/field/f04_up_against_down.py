pos = 12.0     # m, up-positive
vel = 2.0      # m/s, down-positive (NED)
horizon = 3.0
closest = pos if (pos >= 0 and vel >= 0) else abs(pos - vel * horizon)
print("WRONG" if abs(closest - 6.0) > 1e-9 else "correct", closest)
