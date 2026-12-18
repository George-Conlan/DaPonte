gap = 1200.0       # cm, location.alt difference
closing = 2.0      # m/s
horizon = 3.0      # s
closest = gap + closing * horizon    # cm + m
print("WRONG" if abs(closest - 18.0) > 1e-6 else "correct", closest)
