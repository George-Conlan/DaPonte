on_a = 5.0              # N, on body A
reported_on_b = on_a
print("WRONG" if abs(reported_on_b + 5.0) > 1e-06 else "correct", reported_on_b)
